# LEAP Database Schema Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the Django models, migrations and constraint tests for LEAP's system of record — papers, extraction, human review, validated observations, representations, prediction and evaluation.

**Architecture:** One Django app (`leap`) whose `models.py` becomes a `models/` package split by responsibility. Postgres is the eventual system of record, but this work is models-only and must run on the SQLite that CI uses today; Neo4j is not touched. The review workflow's two non-obvious transitions (approve-then-promote, and supersession across extraction runs) live in a thin `leap/services/curation.py` rather than in model `save()` overrides, so they are testable in isolation.

**Tech Stack:** Python 3.12, Django 5.2, `uv`, SQLite (tests and CI), Django's own test runner.

**Spec:** `docs/superpowers/specs/2026-12-17-database-schema-design.md`

## Global Constraints

- Python 3.12 and Django 5.2. Add dependencies with `uv add`, never pip.
- All code lives under `src/`. Commands run from `src/`.
- **SQLite-runnable only.** No `ArrayField`, no `pgvector`, no Postgres-only JSON lookups, no `db_collation`. Nothing may import the Neo4j driver, Celery or Redis.
- Every task that changes a model ships its migration in the same commit. CI runs `makemigrations --check --dry-run` and fails otherwise.
- Tests run with `python manage.py test`, not pytest. Test files live in `src/leap/tests/` as a package.
- `celery_task_id` is a plain `CharField(blank=True)` everywhere. Job status is set synchronously or in fixtures.
- Every `CheckConstraint` gets a test asserting `IntegrityError` on violation, because constraints are being exercised on SQLite rather than the production engine.
- All enumerations are `models.TextChoices` classes in `leap/models/enums.py`. No bare strings in field `choices`.
- Every model inherits `TimeStamped` (`created_at`, `updated_at`), and the app's `default_auto_field` is already `BigAutoField`.
- `GraphSyncLog` is created as a table so the migration exists. Nothing writes to it in this work.

## Review Focus

Five things the spec implies, that a reasonable user would expect to work, and that no task's happy-path test would catch. Each has a test added to the task that owns the code.

1. **Re-uploading the same PDF** (identical `sha256`) must be rejected cleanly, not crash with a raw `IntegrityError` surfacing to a user — Task 3.
2. **A `WEAK` observation created without `negative_origin`** is the easiest constraint in the whole schema to forget, and silently admitting it breaks the comparison the project exists to make — Task 7.
3. **An `EvidenceSnippet` whose offsets do not match its `quote`** inside the chunk text — this happens the moment a paper is re-ingested with a different parser, and it silently corrupts the review UI's highlighting — Task 4.
4. **Approving a record whose mentions are unresolved** must leave `APPROVED_UNRESOLVED` with no Observation and no half-written state, and promoting twice must not create two Observations — Task 8.
5. **Merging an entity that pending mentions and non-current observations still point at** must repoint every one of them; a missed table leaves a `PROTECT` violation or a dangling reference that only shows up months later — Task 10.

---

### Task 1: Test package, enums and the shared base

**Files:**
- Delete: `src/leap/tests.py`
- Create: `src/leap/tests/__init__.py`
- Create: `src/leap/models/__init__.py`
- Create: `src/leap/models/enums.py`
- Create: `src/leap/models/base.py`
- Delete: `src/leap/models.py`
- Test: `src/leap/tests/test_enums.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `leap.models.base.TimeStamped` (abstract, fields `created_at = DateTimeField(auto_now_add=True)`, `updated_at = DateTimeField(auto_now=True)`, `Meta.abstract = True`). In `leap/models/enums.py`, these `TextChoices` classes with exactly these members (values are the lowercase of each member name unless given):
  - `JobStatus`: PENDING, RUNNING, SUCCEEDED, FAILED
  - `ChunkKind`: TEXT, TABLE
  - `ActivityResult`: ACTIVE, WEAK, INACTIVE, UNKNOWN
  - `DataSource`: LITERATURE, BRENDA, UNIPROT, SYNTHETIC, COMPUTED
  - `NegativeOrigin`: REPORTED_INACTIVE, REPORTED_WEAK, CURATED_NEGATIVE, SYNTHETIC_RANDOM, SYNTHETIC_DECOY
  - `ReviewState`: PENDING, APPROVED_UNRESOLVED, APPROVED, REJECTED, SUPERSEDED
  - `ReviewDecisionType`: APPROVE, APPROVE_WITH_EDITS, REJECT
  - `RejectionReason`: NOT_AN_EXPERIMENT, UNSUPPORTED_BY_TEXT, DUPLICATE, WRONG_ENTITY, OUT_OF_SCOPE, OTHER
  - `ResolutionMethod`: MANUAL, EXACT_MATCH, UNIPROT_API, PUBCHEM_API, RDKIT_PARSE, FUZZY, LLM
  - `ModelKind`: EXTRACTION_LLM, PROTEIN_EMBEDDER, CHEM_FINGERPRINT, GRAPH_SCORER, RERANKER
  - `ActivityMetric`: KCAT, KM, KCAT_KM, SPECIFIC_ACTIVITY, PERCENT_DEGRADATION, RELATIVE_ACTIVITY
  - `PredictionStatus`: RESOLVING, PENDING, RUNNING, SUCCEEDED, FAILED
  - `NegativesUsed`: SYNTHETIC_ONLY, REAL_ONLY, COMBINED, NONE
  - `SplitKind`: TRAIN, VALIDATION, TEST, HELD_OUT
  - `GraphSyncMode`: INCREMENTAL, FULL
- `leap/models/__init__.py` re-exports every model and enum, so `from leap.models import Paper` works for the rest of the plan. Each later task appends its own re-exports.

- [ ] **Step 1: Write the failing test**

```python
# src/leap/tests/test_enums.py
from django.test import SimpleTestCase
from leap.models.enums import ActivityResult, NegativeOrigin, ReviewState


class EnumTests(SimpleTestCase):
    def test_activity_result_members(self):
        self.assertEqual(
            [c.name for c in ActivityResult],
            ["ACTIVE", "WEAK", "INACTIVE", "UNKNOWN"],
        )

    def test_negative_origin_separates_reported_from_synthetic(self):
        self.assertIn(NegativeOrigin.REPORTED_INACTIVE, NegativeOrigin)
        self.assertIn(NegativeOrigin.SYNTHETIC_RANDOM, NegativeOrigin)

    def test_review_state_has_unresolved_approval(self):
        self.assertIn("APPROVED_UNRESOLVED", [c.name for c in ReviewState])
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd src && uv run python manage.py test leap.tests.test_enums -v 2`
Expected: FAIL with `ModuleNotFoundError: No module named 'leap.models.enums'`

- [ ] **Step 3: Create the package**

Delete `leap/models.py` and `leap/tests.py`. Create `leap/models/` and `leap/tests/` as packages. Write `enums.py` and `base.py` to the Interfaces block above. `leap/models/__init__.py` re-exports `TimeStamped` and every enum.

- [ ] **Step 4: Run tests and `manage.py check`**

Run: `cd src && uv run python manage.py test leap -v 2 && uv run python manage.py check`
Expected: PASS, `System check identified no issues`

- [ ] **Step 5: Commit**

```bash
git add src/leap/models src/leap/tests
git rm src/leap/models.py src/leap/tests.py
git commit -m "feat(leap): add model package, shared enums and TimeStamped base"
```

---

### Task 2: Model registry

**Files:**
- Create: `src/leap/models/representations.py`
- Test: `src/leap/tests/test_representations.py`
- Migration: `src/leap/migrations/0001_initial.py`

**Interfaces:**
- Consumes: `TimeStamped`, `ModelKind`.
- Produces: `ModelVersion` with fields `kind` (choices=ModelKind), `name` (CharField 200), `version` (CharField 50), `artifact_path` (CharField 500, blank), `parameters` (JSONField, default=dict), `trained_at` (DateTimeField, null), `metrics` (JSONField, default=dict), `is_active` (BooleanField, default=False), `notes` (TextField, blank). `Meta.constraints` includes `UniqueConstraint(fields=["kind", "name", "version"], name="uniq_modelversion_kind_name_version")`.

This is first because `ExtractionRun` and `ProteinEmbedding` both point at it.

- [ ] **Step 1: Write the failing test**

```python
# src/leap/tests/test_representations.py
from django.db import IntegrityError, transaction
from django.test import TestCase
from leap.models import ModelKind, ModelVersion


class ModelVersionTests(TestCase):
    def test_same_kind_name_and_version_is_rejected(self):
        ModelVersion.objects.create(
            kind=ModelKind.EXTRACTION_LLM, name="qwen3-4b", version="1"
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            ModelVersion.objects.create(
                kind=ModelKind.EXTRACTION_LLM, name="qwen3-4b", version="1"
            )

    def test_same_name_different_version_is_allowed(self):
        ModelVersion.objects.create(
            kind=ModelKind.EXTRACTION_LLM, name="qwen3-4b", version="1"
        )
        ModelVersion.objects.create(
            kind=ModelKind.EXTRACTION_LLM, name="qwen3-4b", version="2-qlora"
        )
        self.assertEqual(ModelVersion.objects.count(), 2)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd src && uv run python manage.py test leap.tests.test_representations -v 2`
Expected: FAIL — `ModelVersion` cannot be imported from `leap.models`

- [ ] **Step 3: Implement `ModelVersion` in `leap/models/representations.py`**

Add it to `leap/models/__init__.py`'s re-exports.

- [ ] **Step 4: Make the migration and run the tests**

Run: `cd src && uv run python manage.py makemigrations leap && uv run python manage.py test leap -v 2`
Expected: migration `0001_initial` created; tests PASS

- [ ] **Step 5: Commit**

```bash
git add src/leap/models src/leap/tests src/leap/migrations
git commit -m "feat(leap): add ModelVersion registry"
```

---

### Task 3: Papers and ingestion

**Files:**
- Create: `src/leap/models/papers.py`
- Test: `src/leap/tests/test_papers.py`

**Interfaces:**
- Consumes: `TimeStamped`, `JobStatus`, `ChunkKind`.
- Produces:
  - `Paper` — `title` (CharField 500), `doi` (CharField 255, null=True, blank=True, unique=True), `authors` (TextField, blank), `journal` (CharField 300, blank), `year` (PositiveSmallIntegerField, null), `abstract` (TextField, blank), `external_id` (CharField 100, blank), `source_url` (URLField, blank), `pdf` (FileField, upload_to="papers/"), `sha256` (CharField 64, unique=True), `page_count` (PositiveSmallIntegerField, null), `license_note` (CharField 300, blank), `uploaded_by` (FK to `settings.AUTH_USER_MODEL`, on_delete=PROTECT).
  - `IngestionJob` — `paper` (FK, CASCADE), `status` (choices=JobStatus, default=PENDING), `celery_task_id` (CharField 255, blank), `parser` (CharField 50), `parser_version` (CharField 50, blank), `full_text` (TextField, blank), `started_at`/`finished_at` (null), `error_message` (TextField, blank), `chunk_count` (PositiveIntegerField, default=0).
  - `DocumentChunk` — `paper` (FK, CASCADE), `ingestion_job` (FK, CASCADE), `ordinal` (PositiveIntegerField), `section_label` (CharField 200, blank), `page_start`/`page_end` (PositiveSmallIntegerField), `char_start`/`char_end` (PositiveIntegerField), `text` (TextField), `kind` (choices=ChunkKind, default=TEXT). `UniqueConstraint(["ingestion_job", "ordinal"])`, `Index(["paper", "ordinal"])`.

`doi` must be `null=True` rather than blank-string-unique, or two papers without a DOI collide.

- [ ] **Step 1: Write the failing tests**

```python
# src/leap/tests/test_papers.py — key assertions
class PaperTests(TestCase):
    def test_duplicate_sha256_is_rejected(self):
        # Review Focus 1: re-uploading the same PDF
        make_paper(sha256="a" * 64)
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_paper(sha256="a" * 64)

    def test_two_papers_without_a_doi_are_allowed(self):
        make_paper(sha256="a" * 64, doi=None)
        make_paper(sha256="b" * 64, doi=None)
        self.assertEqual(Paper.objects.count(), 2)

    def test_duplicate_doi_is_rejected(self):
        make_paper(sha256="a" * 64, doi="10.1000/x")
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_paper(sha256="b" * 64, doi="10.1000/x")


class DocumentChunkTests(TestCase):
    def test_ordinal_is_unique_within_an_ingestion_job(self): ...

    def test_same_ordinal_in_a_second_job_is_allowed(self):
        # a re-ingestion produces its own chunk sequence
        ...
```

Put `make_paper(**overrides)` and the other builders in `src/leap/tests/factories.py`; every later task uses them.

- [ ] **Step 2: Run test to verify it fails**

Run: `cd src && uv run python manage.py test leap.tests.test_papers -v 2`
Expected: FAIL — `Paper` cannot be imported

- [ ] **Step 3: Implement the three models in `leap/models/papers.py`**

- [ ] **Step 4: Migration and tests**

Run: `cd src && uv run python manage.py makemigrations leap && uv run python manage.py test leap -v 2`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/leap src/leap/migrations
git commit -m "feat(leap): add Paper, IngestionJob and DocumentChunk"
```

---

### Task 4: Extraction records and evidence

**Files:**
- Create: `src/leap/models/extraction.py`
- Create: `src/leap/management/commands/check_evidence_offsets.py`
- Create: `src/leap/management/__init__.py`, `src/leap/management/commands/__init__.py`
- Test: `src/leap/tests/test_extraction.py`

**Interfaces:**
- Consumes: `Paper`, `DocumentChunk`, `ModelVersion`, `JobStatus`, `ActivityResult`, `ReviewState`.
- Produces:
  - `ExtractionRun` — `paper` (FK, CASCADE), `model_version` (FK, PROTECT), `prompt_version` (CharField 50), `status`, `celery_task_id`, `started_at`/`finished_at`, `error_message`, `records_created` (PositiveIntegerField, default=0), `raw_response` (TextField, blank).
  - `ExtractedRecord` — `extraction_run` (FK, PROTECT), `paper` (FK, CASCADE), `enzyme_text` (CharField 300), `substrate_text` (CharField 300), `product_text` (CharField 300, blank), `organism_text` (CharField 200, blank), `activity_text` (CharField 100), `activity_guess` (choices=ActivityResult, blank), `conditions_raw` (JSONField, default=dict), `model_confidence` (FloatField, null), `match_key` (CharField 650, db_index=True), `review_state` (choices=ReviewState, default=PENDING). `Index(["review_state", "created_at"])`, `Index(["paper"])`.
  - `ExtractedRecord.build_match_key(paper_id: int, enzyme_text: str, substrate_text: str) -> str` — a `staticmethod` returning `f"{paper_id}|{norm(enzyme_text)}|{norm(substrate_text)}"` where `norm` lowercases and collapses runs of whitespace to one space. `save()` sets `match_key` from the instance's own fields when it is empty.
  - `EvidenceSnippet` — `extracted_record` (FK, CASCADE), `chunk` (FK, PROTECT), `field_name` (CharField 50), `quote` (TextField), `page` (PositiveSmallIntegerField), `char_start`/`char_end` (PositiveIntegerField).
  - `EvidenceSnippet.offsets_match_quote() -> bool` — True when `chunk.text[char_start:char_end] == quote`. Offsets are **chunk-relative** (spec §7.1).
  - Management command `check_evidence_offsets` — prints every snippet whose `offsets_match_quote()` is False as `"<id>: <field_name> on record <record_id>"`, and exits non-zero if any were found.

- [ ] **Step 1: Write the failing tests**

```python
class MatchKeyTests(TestCase):
    def test_match_key_normalises_case_and_whitespace(self):
        self.assertEqual(
            ExtractedRecord.build_match_key(7, "  Laccase   A ", "BISPHENOL a"),
            "7|laccase a|bisphenol a",
        )

    def test_save_populates_match_key(self): ...


class EvidenceSnippetTests(TestCase):
    def test_offsets_matching_quote(self):
        # Review Focus 3
        chunk = make_chunk(text="no activity was detected for laccase A")
        snippet = make_snippet(chunk=chunk, quote="no activity", char_start=0, char_end=11)
        self.assertTrue(snippet.offsets_match_quote())

    def test_offsets_not_matching_quote(self):
        chunk = make_chunk(text="no activity was detected for laccase A")
        snippet = make_snippet(chunk=chunk, quote="no activity", char_start=5, char_end=16)
        self.assertFalse(snippet.offsets_match_quote())


class CheckEvidenceOffsetsCommandTests(TestCase):
    def test_command_reports_mismatched_snippets(self):
        # call_command("check_evidence_offsets", stdout=out) raises CommandError
        # and names the offending snippet
        ...
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd src && uv run python manage.py test leap.tests.test_extraction -v 2`
Expected: FAIL — `ExtractedRecord` cannot be imported

- [ ] **Step 3: Implement the three models, `build_match_key`, `offsets_match_quote` and the command**

- [ ] **Step 4: Migration and tests**

Run: `cd src && uv run python manage.py makemigrations leap && uv run python manage.py test leap -v 2`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/leap
git commit -m "feat(leap): add extraction records, evidence snippets and offset check"
```

---

### Task 5: Canonical biological entities

**Files:**
- Create: `src/leap/models/entities.py`
- Test: `src/leap/tests/test_entities.py`

**Interfaces:**
- Consumes: `TimeStamped`, `DataSource`.
- Produces:
  - `Organism` — `name` (CharField 300, unique), `ncbi_taxon_id` (PositiveIntegerField, null, unique).
  - `Enzyme` — `uniprot_accession` (CharField 20, null, blank, unique), `ec_number` (CharField 20, blank, db_index=True), `name` (CharField 300), `organism` (FK Organism, null, PROTECT), `sequence` (TextField, blank), `sequence_sha256` (CharField 64, blank, db_index=True), `source` (choices=DataSource), `brenda_id` (CharField 50, blank). `CheckConstraint` named `enzyme_identifiable`: `uniprot_accession` is not null, **or** `name` is non-empty and `organism` is not null.
  - `Compound` — `inchikey` (CharField 27, null, blank, unique), `canonical_smiles` (TextField, blank), `name` (CharField 300), `chebi_id` (CharField 50, blank), `pubchem_cid` (CharField 50, blank), `is_pollutant_of_interest` (BooleanField, default=False), `source` (choices=DataSource).

- [ ] **Step 1: Write the failing tests**

```python
class EnzymeConstraintTests(TestCase):
    def test_accession_alone_is_enough(self): ...

    def test_name_and_organism_alone_is_enough(self): ...

    def test_name_without_accession_or_organism_is_rejected(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Enzyme.objects.create(name="laccase", source=DataSource.LITERATURE)


class CompoundTests(TestCase):
    def test_compound_without_a_structure_is_allowed(self):
        # a name-only compound must still be storable (spec §7.4)
        Compound.objects.create(name="unidentified metabolite", source=DataSource.LITERATURE)

    def test_two_compounds_without_an_inchikey_are_allowed(self): ...
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd src && uv run python manage.py test leap.tests.test_entities -v 2`
Expected: FAIL — `Enzyme` cannot be imported

- [ ] **Step 3: Implement the three models in `leap/models/entities.py`**

Write `enzyme_identifiable` with `Q` objects; on SQLite an empty `name` is `""`, not NULL, so compare against `""`.

- [ ] **Step 4: Migration and tests**

Run: `cd src && uv run python manage.py makemigrations leap && uv run python manage.py test leap -v 2`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/leap
git commit -m "feat(leap): add Organism, Enzyme and Compound"
```

---

### Task 6: Mentions

**Files:**
- Modify: `src/leap/models/entities.py`
- Test: `src/leap/tests/test_mentions.py`

**Interfaces:**
- Consumes: `Enzyme`, `Compound`, `Paper`, `ExtractedRecord`, `ResolutionMethod`.
- Produces: abstract `Mention` (`surface_text` CharField 300, `normalised_text` CharField 300 db_index=True, `paper` FK CASCADE, `extracted_record` FK null CASCADE, `resolution_method` choices blank, `resolution_confidence` FloatField null, `resolved_by` FK to user null PROTECT, `resolved_at` null) and two concrete subclasses `EnzymeMention` and `CompoundMention`, each adding `resolved_to` (FK to `Enzyme` / `Compound`, null, PROTECT, related_name="mentions").
- `Mention.normalise(text: str) -> str` — same normalisation as `build_match_key`'s `norm`; import it from one place rather than writing it twice. `save()` populates `normalised_text`.
- `Mention.is_resolved` property — `resolved_to_id is not None`.

- [ ] **Step 1: Write the failing tests**

```python
class MentionTests(TestCase):
    def test_normalised_text_is_populated_on_save(self): ...

    def test_unresolved_mention_is_allowed(self):
        m = make_enzyme_mention(resolved_to=None)
        self.assertFalse(m.is_resolved)

    def test_resolved_mention_reports_resolved(self): ...
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd src && uv run python manage.py test leap.tests.test_mentions -v 2`
Expected: FAIL — `EnzymeMention` cannot be imported

- [ ] **Step 3: Implement `Mention`, `EnzymeMention`, `CompoundMention`**

Move the normalisation helper into `leap/models/base.py` and have Task 4's `build_match_key` call it.

- [ ] **Step 4: Migration and tests**

Run: `cd src && uv run python manage.py makemigrations leap && uv run python manage.py test leap -v 2`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/leap
git commit -m "feat(leap): add enzyme and compound mentions"
```

---

### Task 7: Observations, imports and label sets

**Files:**
- Create: `src/leap/models/observations.py`
- Create: `src/leap/querysets.py`
- Test: `src/leap/tests/test_observations.py`

**Interfaces:**
- Consumes: `Enzyme`, `Compound`, `Paper`, `ExtractedRecord`, `ActivityResult`, `ActivityMetric`, `DataSource`, `NegativeOrigin`.
- Produces:
  - `DataImport` — `source` (choices=DataSource), `release` (CharField 100), `imported_at` (DateTimeField, null), `imported_by` (FK user, null, PROTECT), `row_count` (PositiveIntegerField, default=0), `notes` (TextField, blank), `source_file` (FileField, blank), `parameters` (JSONField, default=dict).
  - `Observation` — fields exactly as spec §7.5: `enzyme` (FK PROTECT), `substrate` (FK Compound PROTECT, related_name="observations_as_substrate"), `product` (FK Compound null PROTECT, related_name="observations_as_product"), `activity`, `activity_metric` (blank), `activity_value` (FloatField null), `activity_unit` (CharField 50 blank), `ph`/`temperature_c`/`duration_minutes` (FloatField null), `conditions` (JSONField default=dict), `source`, `negative_origin` (blank), `paper` (FK null PROTECT), `extracted_record` (OneToOne null PROTECT), `data_import` (FK null PROTECT), `external_ref` (CharField 100 blank), `is_current` (BooleanField default=True).
  - Three `CheckConstraint`s, named `observation_negative_origin_required`, `observation_synthetic_provenance`, `observation_literature_provenance`:
    1. `negative_origin` non-empty when `activity` in (INACTIVE, WEAK); empty when `activity` in (ACTIVE, UNKNOWN).
    2. `source == SYNTHETIC` implies `negative_origin` in the two `SYNTHETIC_*` values **and** `paper` is null **and** `extracted_record` is null.
    3. `source == LITERATURE` implies `extracted_record` is not null.
  - Indexes on `["enzyme", "substrate"]`, `["activity", "source"]`, `["source", "negative_origin"]`, `["is_current"]`. **No** uniqueness on (`enzyme`, `substrate`).
  - `ObservationQuerySet` in `leap/querysets.py` with `current()`, `positives()`, `real_negatives()`, `synthetic_negatives()`, `weak()`, `for_negatives_used(value: NegativesUsed)`. `real_negatives()` is `activity=INACTIVE` only — weak results are **not** negatives (spec §7.5). `Observation.objects` uses it. Nothing outside this module may filter on `activity` directly.

- [ ] **Step 1: Write the failing tests**

```python
class ObservationConstraintTests(TestCase):
    def test_weak_without_negative_origin_is_rejected(self):
        # Review Focus 2
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_observation(activity=ActivityResult.WEAK, negative_origin="")

    def test_inactive_without_negative_origin_is_rejected(self): ...

    def test_active_with_a_negative_origin_is_rejected(self): ...

    def test_unknown_with_a_negative_origin_is_rejected(self): ...

    def test_synthetic_may_not_cite_a_paper(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_observation(
                source=DataSource.SYNTHETIC,
                negative_origin=NegativeOrigin.SYNTHETIC_RANDOM,
                activity=ActivityResult.INACTIVE,
                paper=make_paper(),
            )

    def test_literature_requires_an_extracted_record(self): ...

    def test_same_pair_may_be_observed_twice(self):
        # two papers reporting one pair is evidence, not a duplicate
        ...


class LabelSetTests(TestCase):
    def test_real_negatives_excludes_weak(self):
        make_observation(activity=ActivityResult.INACTIVE,
                         negative_origin=NegativeOrigin.REPORTED_INACTIVE)
        make_observation(activity=ActivityResult.WEAK,
                         negative_origin=NegativeOrigin.REPORTED_WEAK)
        self.assertEqual(Observation.objects.real_negatives().count(), 1)

    def test_real_negatives_excludes_synthetic(self): ...

    def test_current_excludes_superseded_rows(self): ...

    def test_for_negatives_used_combined_includes_both_sets(self): ...
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd src && uv run python manage.py test leap.tests.test_observations -v 2`
Expected: FAIL — `Observation` cannot be imported

- [ ] **Step 3: Implement `DataImport`, `Observation` and `ObservationQuerySet`**

The three constraints are `Q` compositions; on SQLite blank enum fields are `""`.

- [ ] **Step 4: Migration and tests**

Run: `cd src && uv run python manage.py makemigrations leap && uv run python manage.py test leap -v 2`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/leap
git commit -m "feat(leap): add Observation, DataImport and label-set querysets"
```

---

### Task 8: Review decisions, approval and supersession

**Files:**
- Create: `src/leap/models/review.py`
- Create: `src/leap/services/__init__.py`
- Create: `src/leap/services/curation.py`
- Test: `src/leap/tests/test_review.py`
- Test: `src/leap/tests/test_curation.py`

This is the heart of the schema. The two transitions here are the ones the design doc had to resolve explicitly.

**Interfaces:**
- Consumes: `ExtractedRecord`, `Observation`, `EnzymeMention`, `CompoundMention`, `ReviewState`, `ReviewDecisionType`, `RejectionReason`.
- Produces:
  - `ReviewDecision` — `extracted_record` (FK PROTECT), `reviewer` (FK user PROTECT), `decision` (choices=ReviewDecisionType), `rejection_reason` (choices, blank), `note` (TextField blank), `field_changes` (JSONField, default=list), `observation` (OneToOne Observation, null, PROTECT). Append-only by convention; nothing updates an existing row.
  - `ReviewDecision.CHANGEABLE_FIELDS` — the frozen set `{"enzyme_text", "substrate_text", "product_text", "organism_text", "activity_text", "activity_guess", "conditions_raw"}`, plus any `conditions_raw.<key>` form. A `field_changes` entry is `{"field": str, "original": Any, "corrected": Any}`.
  - `ReviewDecision.clean()` rejects a `field` outside that set, so resolution changes cannot leak into the extraction-accuracy metric (spec §7.3).
  - In `leap/services/curation.py`:
    - `approve_record(record: ExtractedRecord, reviewer, field_changes: list[dict] | None = None, **observation_kwargs) -> ReviewDecision` — writes the decision, and if every enzyme and compound mention on the record is resolved, creates the `Observation` (`source=LITERATURE`, `extracted_record=record`, `paper=record.paper`) in the same transaction and sets `review_state=APPROVED`. Otherwise leaves `decision.observation` null and sets `review_state=APPROVED_UNRESOLVED`. On approval it applies the supersession rule: any other `APPROVED` record with the same `match_key` from a *different* `extraction_run` moves to `SUPERSEDED` and its observation's `is_current` becomes False.
    - `promote_record(record: ExtractedRecord, **observation_kwargs) -> Observation` — for an `APPROVED_UNRESOLVED` record whose mentions have since been resolved: creates the Observation, attaches it to the latest approving `ReviewDecision`, moves `review_state` to `APPROVED`. Raises `ValueError` if the record is not `APPROVED_UNRESOLVED` or any mention is still unresolved. Idempotent: a second call returns the existing Observation without creating another.
    - `reject_record(record, reviewer, reason: RejectionReason, note: str = "") -> ReviewDecision`.
  - Everything runs inside `transaction.atomic()`. Nothing else in the codebase writes `review_state` or `is_current`.

- [ ] **Step 1: Write the failing tests**

```python
# test_curation.py — the behaviours that matter
class ApproveRecordTests(TestCase):
    def test_approving_with_resolved_mentions_creates_an_observation(self): ...

    def test_approving_with_an_unresolved_mention_creates_no_observation(self):
        # Review Focus 4
        record = make_record_with_mentions(enzyme_resolved=False)
        decision = approve_record(record, reviewer=user, **obs_kwargs)
        record.refresh_from_db()
        self.assertEqual(record.review_state, ReviewState.APPROVED_UNRESOLVED)
        self.assertIsNone(decision.observation)
        self.assertEqual(Observation.objects.count(), 0)


class PromoteRecordTests(TestCase):
    def test_promoting_after_resolution_creates_the_observation(self): ...

    def test_promoting_twice_creates_only_one_observation(self):
        # Review Focus 4
        ...

    def test_promoting_an_unresolved_record_raises(self): ...

    def test_promoting_a_pending_record_raises(self): ...


class SupersessionTests(TestCase):
    def test_approving_a_rerun_record_supersedes_the_earlier_one(self):
        # same paper, same match_key, different ExtractionRun
        self.assertEqual(old_record.review_state, ReviewState.SUPERSEDED)
        self.assertFalse(old_observation.is_current)

    def test_a_matching_record_in_the_same_run_is_not_superseded(self): ...

    def test_the_same_pair_from_a_different_paper_is_not_superseded(self): ...


# test_review.py
class FieldChangesTests(TestCase):
    def test_a_change_to_an_unknown_field_is_rejected(self):
        with self.assertRaises(ValidationError):
            decision.full_clean()

    def test_a_conditions_subkey_change_is_accepted(self):
        # field == "conditions_raw.ph"
        ...

    def test_applying_field_changes_reproduces_the_approved_record(self):
        # the invariant the immutability design exists for (spec §7.3)
        ...
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd src && uv run python manage.py test leap.tests.test_review leap.tests.test_curation -v 2`
Expected: FAIL — `leap.services.curation` does not exist

- [ ] **Step 3: Implement `ReviewDecision` and the three service functions**

- [ ] **Step 4: Migration and tests**

Run: `cd src && uv run python manage.py makemigrations leap && uv run python manage.py test leap -v 2`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/leap
git commit -m "feat(leap): add review decisions, approval, promotion and supersession"
```

---

### Task 9: Protein embeddings and chemical fingerprints

**Files:**
- Modify: `src/leap/models/representations.py`
- Test: `src/leap/tests/test_representations.py`

**Interfaces:**
- Consumes: `Enzyme`, `Compound`, `ModelVersion`.
- Produces:
  - `ProteinEmbedding` — `enzyme` (FK CASCADE), `model_version` (FK PROTECT), `dim` (PositiveIntegerField), `vector_path` (CharField 500). `UniqueConstraint(["enzyme", "model_version"])`. The vector itself is **not** a column.
  - `CompoundFingerprint` — `compound` (FK CASCADE), `fingerprint_type` (CharField 50), `bits` (BinaryField), `rdkit_version` (CharField 50, blank). `UniqueConstraint(["compound", "fingerprint_type"])`.

- [ ] **Step 1: Write the failing tests**

```python
class ProteinEmbeddingTests(TestCase):
    def test_one_embedding_per_enzyme_and_model_version(self): ...

    def test_two_model_versions_may_embed_the_same_enzyme(self): ...


class CompoundFingerprintTests(TestCase):
    def test_one_fingerprint_per_compound_and_type(self): ...

    def test_bits_round_trip_as_bytes(self): ...
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd src && uv run python manage.py test leap.tests.test_representations -v 2`
Expected: FAIL — `ProteinEmbedding` cannot be imported

- [ ] **Step 3: Implement both models**

- [ ] **Step 4: Migration and tests**

Run: `cd src && uv run python manage.py makemigrations leap && uv run python manage.py test leap -v 2`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/leap
git commit -m "feat(leap): add protein embedding and compound fingerprint records"
```

---

### Task 10: Entity merge

**Files:**
- Modify: `src/leap/models/entities.py`
- Create: `src/leap/services/merge.py`
- Create: `src/leap/management/commands/merge_entities.py`
- Test: `src/leap/tests/test_merge.py`

**Interfaces:**
- Consumes: `Enzyme`, `Compound`, `Observation`, `EnzymeMention`, `CompoundMention`, `ProteinEmbedding`, `CompoundFingerprint`.
- Produces:
  - `EntityMerge` — `entity_type` (CharField 20, values "enzyme"/"compound"), `merged_from_id` (BigIntegerField), `merged_from_repr` (TextField — a text snapshot of the deleted row), `merged_into_enzyme` (FK Enzyme null CASCADE), `merged_into_compound` (FK Compound null CASCADE), `merged_by` (FK user null PROTECT), `reason` (TextField blank).
  - `leap.services.merge.merge_enzymes(duplicate: Enzyme, survivor: Enzyme, merged_by=None, reason: str = "") -> EntityMerge` and `merge_compounds(...)` — inside one `transaction.atomic()`: repoint every `Observation` (as enzyme, or as both `substrate` and `product` for compounds, **including non-current rows**), every mention's `resolved_to` (**including mentions on pending and rejected records**), every `ProteinEmbedding` / `CompoundFingerprint`, write the `EntityMerge` snapshot, then delete the duplicate. Raise `ValueError` if `duplicate == survivor`.
  - Management command `merge_entities <enzyme|compound> <duplicate_id> <survivor_id> [--reason]`.

- [ ] **Step 1: Write the failing tests**

```python
class MergeEnzymeTests(TestCase):
    def test_merge_repoints_observations_and_deletes_the_duplicate(self): ...

    def test_merge_repoints_non_current_observations(self):
        # Review Focus 5 — a PROTECT violation hides here
        ...

    def test_merge_repoints_mentions_on_pending_records(self):
        # Review Focus 5
        ...

    def test_merge_repoints_embeddings(self): ...

    def test_merge_records_a_snapshot_of_the_deleted_row(self):
        merge = merge_enzymes(dup, survivor)
        self.assertIn(dup.name, merge.merged_from_repr)
        self.assertEqual(merge.merged_from_id, dup_id)

    def test_merging_an_entity_into_itself_raises(self): ...


class MergeCompoundTests(TestCase):
    def test_merge_repoints_both_substrate_and_product_references(self): ...
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd src && uv run python manage.py test leap.tests.test_merge -v 2`
Expected: FAIL — `leap.services.merge` does not exist

- [ ] **Step 3: Implement `EntityMerge`, the two merge functions and the command**

- [ ] **Step 4: Migration and tests**

Run: `cd src && uv run python manage.py makemigrations leap && uv run python manage.py test leap -v 2`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/leap
git commit -m "feat(leap): add entity merge with audit record and command"
```

---

### Task 11: Prediction requests and candidate results

**Files:**
- Create: `src/leap/models/prediction.py`
- Test: `src/leap/tests/test_prediction.py`

**Interfaces:**
- Consumes: `Compound`, `Enzyme`, `Observation`, `ModelVersion`, `PredictionStatus`.
- Produces:
  - `PredictionRequest` — `requested_by` (FK user PROTECT), `target_substrate` (FK Compound, **null**, PROTECT), `target_substrate_text` (CharField 300), `target_product` (FK Compound null PROTECT, related_name="prediction_targets"), `ec_constraint` (CharField 20, blank), `top_k` (PositiveIntegerField, default=50), `status` (choices=PredictionStatus, default=RESOLVING), `celery_task_id`, `started_at`/`finished_at`, `error_message` (TextField blank), `graph_config` (JSONField default=dict), `model_version` (FK null PROTECT). `CheckConstraint` named `prediction_succeeded_needs_target`: `status == SUCCEEDED` implies `target_substrate` is not null.
  - `CandidateResult` — `request` (FK CASCADE), `rank` (PositiveIntegerField), `enzyme` (FK PROTECT), `score` (FloatField), `score_components` (JSONField default=dict). `UniqueConstraint(["request", "rank"])` and `UniqueConstraint(["request", "enzyme"])`.
  - `CandidateEvidence` — `candidate_result` (FK CASCADE), `observation` (FK PROTECT), `relation` (CharField 30), `weight` (FloatField null).

- [ ] **Step 1: Write the failing tests**

```python
class PredictionRequestTests(TestCase):
    def test_a_request_may_start_with_only_typed_text(self):
        PredictionRequest.objects.create(
            requested_by=user, target_substrate_text="bisphenol A",
            status=PredictionStatus.RESOLVING,
        )

    def test_succeeding_without_a_resolved_target_is_rejected(self):
        with self.assertRaises(IntegrityError), transaction.atomic(): ...


class CandidateResultTests(TestCase):
    def test_rank_is_unique_within_a_request(self): ...

    def test_an_enzyme_appears_once_per_request(self): ...

    def test_the_same_rank_in_another_request_is_allowed(self): ...
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd src && uv run python manage.py test leap.tests.test_prediction -v 2`
Expected: FAIL — `PredictionRequest` cannot be imported

- [ ] **Step 3: Implement the three models**

- [ ] **Step 4: Migration and tests**

Run: `cd src && uv run python manage.py makemigrations leap && uv run python manage.py test leap -v 2`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/leap
git commit -m "feat(leap): add prediction requests, candidate results and evidence"
```

---

### Task 12: Dataset snapshots, evaluation runs and the graph sync log

**Files:**
- Create: `src/leap/models/evaluation.py`
- Create: `src/leap/models/graph.py`
- Test: `src/leap/tests/test_evaluation.py`

**Interfaces:**
- Consumes: `Observation`, `ModelVersion`, `NegativesUsed`, `SplitKind`, `GraphSyncMode`, `JobStatus`.
- Produces:
  - `DatasetSnapshot` — `name` (CharField 200, unique), `created_by` (FK user null PROTECT), `description` (TextField blank), and `observations = ManyToManyField(Observation, through="SnapshotMembership")`.
  - `SnapshotMembership` — `snapshot` (FK CASCADE), `observation` (FK PROTECT), `split` (choices=SplitKind). `UniqueConstraint(["snapshot", "observation"])` — one row cannot be in two splits of one snapshot.
  - `EvaluationRun` — `name` (CharField 200), `description` (TextField blank), `snapshot` (FK DatasetSnapshot, PROTECT), `negatives_used` (choices=NegativesUsed), `model_version` (FK null PROTECT), `split_strategy` (CharField 100, blank), `parameters` (JSONField default=dict), `metrics` (JSONField default=dict), `observation_count` (PositiveIntegerField, default=0).
  - `GraphSyncLog` — `started_at`/`finished_at` (null), `mode` (choices=GraphSyncMode), `nodes_written`/`relationships_written` (PositiveIntegerField default=0), `status` (choices=JobStatus), `error_message` (TextField blank). Created so the migration exists; nothing writes it yet.

- [ ] **Step 1: Write the failing tests**

```python
class DatasetSnapshotTests(TestCase):
    def test_an_observation_cannot_be_in_two_splits_of_one_snapshot(self): ...

    def test_an_observation_may_appear_in_two_snapshots(self): ...

    def test_a_snapshot_protects_its_observations_from_deletion(self):
        # the whole point: an EvaluationRun's numbers stay reproducible
        with self.assertRaises(ProtectedError):
            observation.delete()


class EvaluationRunTests(TestCase):
    def test_runs_over_one_snapshot_differ_only_by_negatives_used(self):
        # two runs, same snapshot, SYNTHETIC_ONLY vs REAL_ONLY
        ...

    def test_a_run_requires_a_snapshot(self): ...
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd src && uv run python manage.py test leap.tests.test_evaluation -v 2`
Expected: FAIL — `DatasetSnapshot` cannot be imported

- [ ] **Step 3: Implement the four models**

- [ ] **Step 4: Migration and tests**

Run: `cd src && uv run python manage.py makemigrations leap && uv run python manage.py test leap -v 2`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/leap
git commit -m "feat(leap): add dataset snapshots, evaluation runs and graph sync log"
```

---

### Task 13: Admin registration and full CI verification

**Files:**
- Modify: `src/leap/admin.py`
- Test: `src/leap/tests/test_admin.py`

**Interfaces:**
- Consumes: every model.
- Produces: admin registrations. `PaperAdmin` (list_display title/year/doi/uploaded_by, search on title and doi), `ExtractedRecordAdmin` (list_display enzyme_text/substrate_text/activity_text/review_state, `list_filter` on review_state, `EvidenceSnippet` inline, all fields read-only **except** nothing — the record is immutable, so `has_change_permission` returns False), `ObservationAdmin` (list_display enzyme/substrate/activity/source/negative_origin/is_current, list_filter on activity, source, negative_origin, is_current), plus plain registration for the rest.

- [ ] **Step 1: Write the failing test**

```python
class AdminRegistrationTests(TestCase):
    def test_every_leap_model_is_registered(self):
        from django.apps import apps
        from django.contrib import admin
        registered = {m._meta.label for m in admin.site._registry}
        for model in apps.get_app_config("leap").get_models():
            with self.subTest(model=model._meta.label):
                self.assertIn(model._meta.label, registered)

    def test_extracted_records_cannot_be_changed_in_admin(self):
        # immutability is a design invariant, not a convention
        self.assertFalse(
            admin.site._registry[ExtractedRecord].has_change_permission(request)
        )
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd src && uv run python manage.py test leap.tests.test_admin -v 2`
Expected: FAIL — models are not registered

- [ ] **Step 3: Write `leap/admin.py`**

- [ ] **Step 4: Run the full CI sequence from `src/.gitlab-ci.yml`**

Run, from `src/`:

```bash
uv sync --locked --python 3.12
uv run --no-sync python manage.py check
uv run --no-sync python manage.py makemigrations --check --dry-run
uv run --no-sync python manage.py migrate --noinput
uv run --no-sync python manage.py test --noinput
```

Expected: `check` clean, `makemigrations --check` reports no changes, `migrate` applies cleanly to a fresh database, every test passes. Paste the real output; do not claim success without it.

- [ ] **Step 5: Commit**

```bash
git add src/leap
git commit -m "feat(leap): register models in admin and verify CI steps"
```

---

## Notes for the executor

- `src/.python-version` says 3.11 while CI and Docker use 3.12. Match 3.12; do not edit that file as part of this work.
- Do not switch `DATABASES` to Postgres, add Neo4j or Celery, or touch `compose.yaml` or `.gitlab-ci.yml`. Those belong to the infrastructure branch (spec §5).
- If a model needs a field the spec does not mention, stop and ask rather than inventing one — the spec was reviewed field by field.
- **Deliberately out of scope**, though the spec covers them: the BRENDA/UniProt loader that pre-seeds the canonical tables, the Neo4j projection and `rebuild_graph`, and the synthetic-negative generator. This plan builds the tables they write to (`DataImport`, `Observation`, `GraphSyncLog`, `DatasetSnapshot`); the pipelines themselves are separate plans, and BRENDA access is still an open risk (spec §10a).
