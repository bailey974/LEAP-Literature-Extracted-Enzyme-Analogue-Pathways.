# LEAP Database Schema — Design

Date: 2026-12-17
Status: approved design, not yet implemented
Covers: the data model behind paper ingestion, LLM extraction, human review, the
validated dataset, the biological graph, and candidate ranking.

## 1. Intent and why

LEAP turns scientific papers into structured, human-reviewed enzyme-experiment
records, then uses them to rank candidate enzymes for a target pollutant
transformation. The schema has to carry four things that the rest of the system
depends on:

1. **Traceability.** Every validated observation must lead back to a paper, a
   page, and the sentence it came from (FS §3.3, §3.4, §3.14).
2. **Negative results, with their origin recorded.** The central research
   question is whether genuine negatives mined from literature beat synthetic
   ones. If a row cannot say where its negative label came from, that comparison
   is impossible.
3. **Extraction accuracy as measurable data.** The dashboard reports how well
   the LLM extracted (FS §3.13), and QLoRA fine-tuning needs a before/after
   comparison. That means the model's original output has to survive human
   correction.
4. **Entity identity across sources.** Papers, BRENDA and UniProt name the same
   enzyme and the same compound differently (FS §3.4, §3.5 technical issues).

## 2. Goals

- One system of record for papers, uploads, extraction jobs, extracted records,
  review decisions, validated observations, model versions and prediction runs.
- A derived biological graph that can be rebuilt from scratch without data loss.
- Provenance on every observation: literature, BRENDA, UniProt or synthetic.
- An immutable audit trail of the review workflow.
- Assay conditions stored loosely enough to survive schema refinement, but
  queryable where it matters.
- Django migrations for everything relational, so CI's migration check stays
  meaningful.

## 3. Non-goals

- Storing the ML training matrices or embeddings' full numeric payload in
  Postgres row-by-row. Metadata is registered; large arrays live in the file
  store.
- Modelling full metabolic pathways. A pathway is expressed by chaining
  observations, not by a `Pathway` table.
- Reaction stoichiometry, cofactors, kinetics beyond a single reported value.
- User-facing permissions beyond Django's built-in auth and admin (FS §5.1).
- Multi-tenancy. One shared validated dataset.

## 4. Anti-goals

Things that would make this a failure even if it technically works:

- A reviewer's correction silently overwriting the LLM's original output. That
  destroys the extraction-accuracy figures and the fine-tuning comparison.
- An observation whose negative label cannot be traced to either a reported
  inactive experiment or a synthetic generator. That kills the research
  question.
- Neo4j and Postgres drifting apart with no way to tell which is right.
- Enzyme and compound duplicates accumulating silently, so that
  `Trametes versicolor laccase` appears as six unrelated nodes and the graph's
  connectivity becomes meaningless.
- A schema so rigid that discovering a new assay condition in a real paper
  requires a migration and a meeting.

## 5. Constraints

- Two students, one final-year schedule. Curation effort is the bottleneck.
- The extraction schema *will* change once real papers are annotated (FS §3.2).
- Long jobs run on Celery workers, so job state has to be readable from the web
  process (FS §3.12).
- CI fails if a model change has no migration (`src/.gitlab-ci.yml`).
- Python 3.12, Django 5.2, `uv` for dependencies.
- Literature records may only enter the validated dataset after human review
  (FS §3.3, §3.5).
- **This work lands models, migrations and tests only.** `src/` is still a bare
  `startproject`: SQLite, no Postgres, Neo4j, Redis or Celery, and CI runs
  `migrate` + `test` with no service containers. Infrastructure arrives on a
  separate branch. Consequences the builder must respect:
  - Every model and test must run on SQLite. Nothing Postgres-only: no
    `ArrayField`, no `pgvector`, no JSON lookups SQLite cannot serve.
  - `CheckConstraint`s are therefore exercised on SQLite rather than the
    production engine, so each one gets a test asserting `IntegrityError` on
    violation. That pins the behaviour whichever backend runs it.
  - The Neo4j projection (§8) is **design only** for now: no driver dependency,
    no `rebuild_graph` command, nothing writing `GraphSyncLog`. The table may be
    created so the migration exists.
  - Celery is not a dependency yet, so `celery_task_id` is a plain
    `CharField(blank=True)` and job status is set synchronously or in fixtures.

## 6. Approaches considered

### 6.1 Where the data lives

| Option | Trade-off |
|---|---|
| **Split: Postgres as system of record + Neo4j as derived graph** (chosen) | Review workflow, uploads and job state get the ORM, admin, migrations and DRF for free; Neo4j does what it is actually good at. Cost: a sync step, and two stores to run in Docker Compose. |
| Neo4j-primary, as the functional spec literally states | Matches the submitted spec exactly, single store. But all curation CRUD becomes hand-written Cypher, the admin and migration check stop applying to the core workflow, and the audit trail has to be built by hand. |
| Postgres-only, Neo4j deferred | Fastest to a working review pipeline, but the graph is the core ranking mechanism in the spec; deferring it risks it becoming an afterthought. |

**Chosen: the split.** Postgres owns everything; Neo4j holds a rebuildable
projection of the validated subset.

> **Note for the functional spec.** FS §3.4, §4.2 and §5.2 say Neo4j is the main
> structured store and SQLite holds "user accounts and sessions only". This
> design keeps Neo4j as the graph store but moves the system of record to
> Postgres. The documentation should be updated to match before final
> submission; the user-visible behaviour in the spec is unchanged.

### 6.2 Shape of a reported experiment

| Option | Trade-off |
|---|---|
| **Observation-centric** (chosen) | One row per reported enzyme-on-substrate test; product is a nullable field. Simplest curation, full evidence retained. A target transformation exists only as a prediction query, not curated data. |
| Reaction-centric | A `Reaction` (substrate→product) as a first-class entity fits the pathway-gap framing, but adds a third entity-resolution problem, and most literature observations never name a product. |
| Flat pair table | Cheapest for the optional XGBoost step, but discards conditions and evidence, which the spec treats as critical. |

### 6.3 Extracted record vs validated observation

**Chosen: separate rows, kept forever.** The raw extraction is immutable;
approval creates a distinct `Observation` that points back to it, and a
`ReviewDecision` records what the reviewer changed. The alternative — one
mutable row with a status field — is simpler but overwrites the model's original
guess.

### 6.4 Entity identity

**Chosen: mention + canonical entity, linked.** The literal string a paper used
is preserved as a mention; canonical `Enzyme` and `Compound` rows carry the
stable identifiers. A mention may stay unresolved without blocking review.
Rejected: resolving at extraction time (blocks reviewers on identifier lookup
and loses unresolvable-but-good records), and free-text names normalised later
(pushes duplicate-entity pain into the graph pipeline, which the spec already
flags as a risk).

### 6.5 Assay conditions

**Chosen: a few typed columns plus a JSON overflow field.** pH, temperature and
duration are real columns because they get filtered and displayed; the long tail
goes in JSON until real papers show what matters.

## 7. The relational schema

Django app: `leap`. All models get `id` (BigAutoField), and timestamps come from
an abstract `TimeStamped` base (`created_at`, `updated_at`).

Enumerations are `models.TextChoices` classes, not free strings.

### 7.1 Papers and ingestion

**`Paper`** — a scientific source document.

| Field | Type | Notes |
|---|---|---|
| `title` | CharField(500) | |
| `doi` | CharField(255), null, unique | Normalised lowercase, no URL prefix |
| `authors` | TextField | Free text; not modelled as entities |
| `journal` | CharField(300), blank | |
| `year` | PositiveSmallIntegerField, null | |
| `abstract` | TextField, blank | |
| `external_id` | CharField(100), blank | PubMed / OpenAlex id |
| `source_url` | URLField, blank | |
| `pdf` | FileField | Upload to the Docker-volume file store |
| `sha256` | CharField(64), unique | Dedupes re-uploads of the same file |
| `page_count` | PositiveSmallIntegerField, null | |
| `license_note` | CharField(300), blank | FS access/licensing constraint |
| `uploaded_by` | FK(User, PROTECT) | |

Uniqueness: `sha256` unique; `doi` unique when present. Two different PDFs of
the same paper are two `Paper` rows sharing a DOI — rejected, so `doi` is unique
and the second upload is linked to the existing paper instead.

**`IngestionJob`** — PDF → text, one per attempt.

`paper` FK, `status` (PENDING / RUNNING / SUCCEEDED / FAILED), `celery_task_id`,
`parser` (PYMUPDF4LLM / GROBID), `parser_version`, `started_at`, `finished_at`,
`error_message`, `chunk_count`.

A failed job must leave no `ExtractedRecord` rows (FS §3.1, §3.12).

**`DocumentChunk`** — the unit the LLM sees, and the anchor for traceability.

`paper` FK, `ingestion_job` FK, `ordinal` (int), `section_label`
(CharField, blank — "Results", "Table 2"), `page_start`, `page_end`,
`char_start`, `char_end`, `text` (TextField), `kind` (TEXT / TABLE).

Unique together: (`ingestion_job`, `ordinal`). Indexed on (`paper`, `ordinal`).

**Text and coordinate spaces** (builder-check resolution, my call). The full
extracted text of a paper lives on `IngestionJob.full_text` (TextField), not on
`Paper` — re-ingesting with a different parser produces different text, and
tying it to the job keeps both versions. Then:

- `DocumentChunk.char_start/char_end` are offsets into
  `IngestionJob.full_text` (document-relative).
- `EvidenceSnippet.char_start/char_end` are offsets into `DocumentChunk.text`
  (chunk-relative), because that is what the review UI highlights and what the
  validation command can check.

Snippets therefore belong to one ingestion. Re-ingesting a paper invalidates
existing snippets rather than silently shifting them, which is why
`EvidenceSnippet` points at a chunk and the chunk points at a job.

### 7.2 Extraction

**`ExtractionRun`** — one LLM pass over one paper.

`paper` FK, `model_version` FK → `ModelVersion`, `prompt_version` (CharField),
`status`, `celery_task_id`, `started_at`, `finished_at`, `error_message`,
`records_created`, `raw_response` (TextField, blank — kept for debugging).

Several runs per paper are expected: prompted vs fine-tuned Qwen, re-runs after
a prompt change. Records from an old run stay; the review queue filters to the
latest run per paper by default.

**Supersession across runs** (builder-check resolution, my call). Two papers
reporting the same pair are two pieces of evidence, but two *runs over the same
paper* are not two experiments, and double-counting them would corrupt the
observation counts, the `:TESTED_ON` aggregate and the training set. The rule:

- A record's **match key** is (`paper`, normalised `enzyme_text`, normalised
  `substrate_text`), where normalising means lowercased and
  whitespace-collapsed. It is stored as `ExtractedRecord.match_key`
  (CharField, indexed), computed on creation.
- When a record is approved and an earlier record from a *different run on the
  same paper* shares its match key and is `APPROVED`, that earlier record moves
  to `review_state=SUPERSEDED` and its `Observation.is_current` becomes False.
- Nothing else writes `SUPERSEDED` or flips `is_current`. Both are set by this
  one transition, in a single transaction with the approval, and never by hand.
- The match key is a heuristic, not a guarantee. A reviewer who spots a
  duplicate the key missed rejects it with `rejection_reason=DUPLICATE`.

Superseded records and non-current observations are never deleted — they are
the before/after evidence for the extraction-accuracy comparison.

**`ExtractedRecord`** — **immutable**. One candidate experiment as the model
reported it.

| Field | Type | Notes |
|---|---|---|
| `extraction_run` | FK(PROTECT) | |
| `paper` | FK | Denormalised from the run for query convenience |
| `enzyme_text` | CharField(300) | Verbatim from the model |
| `substrate_text` | CharField(300) | |
| `product_text` | CharField(300), blank | |
| `organism_text` | CharField(200), blank | |
| `activity_text` | CharField(100) | Model's own words, pre-normalisation |
| `activity_guess` | CharField, choices=ActivityResult, blank | Model's output mapped onto the enum where possible |
| `conditions_raw` | JSONField | Exactly as returned |
| `model_confidence` | FloatField, null | If the model exposes one |
| `match_key` | CharField(650), indexed | See supersession below |
| `review_state` | CharField, choices (PENDING / APPROVED_UNRESOLVED / APPROVED / REJECTED / SUPERSEDED), default PENDING | Denormalised from the latest `ReviewDecision`; see §7.4 on promotion |

No `save()` override enforces immutability; instead, nothing in the application
writes to an `ExtractedRecord` after creation except `review_state`. This is
stated here so a reviewer knows it is deliberate, and `review_state` is the one
documented exception.

Indexed on (`review_state`, `created_at`) for the queue, and (`paper`).

**`EvidenceSnippet`** — ties a single extracted *field* to its source text
(FS §3.3: "a clear association between each extracted field and its source
evidence").

`extracted_record` FK, `chunk` FK, `field_name` (CharField — `enzyme`,
`substrate`, `activity`, …), `quote` (TextField), `page`, `char_start`,
`char_end`.

A record usually has several snippets. A snippet whose `char_start`/`char_end`
do not match `quote` inside the chunk text is a bug, and a management command
checks this.

### 7.3 Review

**`ReviewDecision`** — append-only. One row per reviewer action.

`extracted_record` FK, `reviewer` FK(User, PROTECT), `decision` (APPROVE /
APPROVE_WITH_EDITS / REJECT), `rejection_reason` (choices: NOT_AN_EXPERIMENT /
UNSUPPORTED_BY_TEXT / DUPLICATE / WRONG_ENTITY / OUT_OF_SCOPE / OTHER, blank),
`note` (TextField, blank), `field_changes` (JSONField), `observation`
(OneToOne → `Observation`, null).

`field_changes` is a list of `{field, original, corrected}`. This is what the
extraction-accuracy dashboard reads: per-field correction rate, straight out of
the review trail, no separate annotation pass needed.

**What counts as a field change** (builder-check resolution, my call). This is
the sole input to the correction-rate metric and the QLoRA before/after
comparison, so it is defined narrowly and precisely:

- Only the verbatim fields of `ExtractedRecord` count: `enzyme_text`,
  `substrate_text`, `product_text`, `organism_text`, `activity_text`,
  `activity_guess`, `conditions_raw`. `field` is exactly one of those names.
- A `conditions_raw` correction is recorded per JSON key, as
  `conditions_raw.ph`, so the metric is per-condition rather than
  all-or-nothing on one blob.
- Changing a mention's `resolved_to` is **not** a field change. That is entity
  resolution, not an extraction error, and it is already recorded on the
  mention via `resolution_method`, `resolved_by` and `resolved_at`. Mixing the
  two would make the LLM look wrong for things it was never asked to do.
- The invariant: applying `field_changes` to the `ExtractedRecord` must
  reproduce exactly what the reviewer approved. This is what the immutability
  design exists for, and it gets a test.
- Rejected records contribute to the fine-tuning set as negative examples
  (keyed by `rejection_reason`), but contribute no `field_changes`.

Reversing a decision means adding a new `ReviewDecision`, not editing the old
one. The latest decision wins, and `ExtractedRecord.review_state` mirrors it.
Rejecting a record that was approved earlier therefore retracts the approval:
its `Observation.is_current` becomes False, the row itself is kept as
before/after evidence, and re-approving reinstates that same row rather than
recording the experiment twice. Retraction and supersession are the only two
transitions that touch `is_current`, and both live in
`leap/services/curation.py`.

### 7.4 Canonical biological entities

**`Organism`** — `name` (unique), `ncbi_taxon_id` (null, unique).

**`Enzyme`**

| Field | Type | Notes |
|---|---|---|
| `uniprot_accession` | CharField(20), null, unique | |
| `ec_number` | CharField(20), blank | Indexed; used to constrain candidate sets |
| `name` | CharField(300) | Preferred display name |
| `organism` | FK(Organism, null, PROTECT) | |
| `sequence` | TextField, blank | Amino acids |
| `sequence_sha256` | CharField(64), blank, indexed | Catches identical sequences under different accessions |
| `source` | CharField, choices=DataSource | Where the canonical record came from |
| `brenda_id` | CharField(50), blank | |

At least one of `uniprot_accession` or (`name` + `organism`) must be present —
a `CheckConstraint`.

**`Compound`**

| Field | Type | Notes |
|---|---|---|
| `inchikey` | CharField(27), null, unique | Primary chemical identity |
| `canonical_smiles` | TextField, blank | RDKit-canonicalised |
| `name` | CharField(300) | |
| `chebi_id`, `pubchem_cid` | CharField, blank | |
| `is_pollutant_of_interest` | BooleanField, default False | Flags the proof-of-concept set |
| `source` | CharField, choices=DataSource | |

A compound with no parseable structure still gets a row (name only, `inchikey`
null), so an observation is never lost for want of a SMILES. Such compounds are
excluded from fingerprint-based similarity, and the dashboard reports how many
there are.

**Where canonical rows come from.** The canonical tables are **pre-seeded by a
`DataImport` from BRENDA and UniProt dumps before review begins**, so a reviewer
resolves a mention by picking from a local table. Review works offline, and
tests and CI never touch the network. `resolution_method` keeps `UNIPROT_API`
and `PUBCHEM_API` as values for a later live-lookup path, but nothing in this
work calls an external API. Build order follows: the import pipeline precedes a
usable review UI.

**Merging duplicates** (builder-check resolution, my call). Silent duplicate
accumulation is an anti-goal, but `Observation.enzyme` is `PROTECT`, so a
duplicate canonical row cannot simply be deleted once observations point at it.
So: a `merge_entities` management command repoints every `Observation`,
`Mention`, `ProteinEmbedding` and `CompoundFingerprint` from the duplicate onto
the survivor inside one transaction, then deletes the duplicate. Merges are
recorded in **`EntityMerge`** (`entity_type`, `merged_from_id`,
`merged_from_repr` — a text snapshot of the row that no longer exists —
`merged_into` FK, `merged_by` FK(User, null), `reason`, `created_at`), so a
merge is auditable after the fact and an accidental one is diagnosable.

**`EnzymeMention` / `CompoundMention`** — share an abstract `Mention` base.

`surface_text` (CharField(300)), `normalised_text` (CharField(300), indexed —
lowercased, whitespace-collapsed), `paper` FK, `extracted_record` FK (null),
`resolved_to` FK → `Enzyme`/`Compound` (null, PROTECT), `resolution_method`
(choices: MANUAL / EXACT_MATCH / UNIPROT_API / PUBCHEM_API / RDKIT_PARSE /
FUZZY / LLM, blank), `resolution_confidence` (FloatField, null),
`resolved_by` FK(User, null), `resolved_at` (null).

`resolved_to` null means unresolved. An unresolved mention does **not** block
approval of the record. This is the deliberate trade-off from §6.4.

**Approval and promotion are two steps** (builder-check resolution, my call —
the first draft contradicted itself here). `Observation.enzyme` and
`.substrate` are non-null FKs to canonical rows, so an approved record whose
mentions are unresolved has nothing to point at. Rather than inventing
placeholder `Enzyme`/`Compound` rows — which walks straight into the
duplicate-entity anti-goal — the Observation simply does not exist yet:

- **Approval** writes a `ReviewDecision`. If the enzyme and substrate mentions
  are both resolved, the same transaction creates the `Observation` and sets
  `ReviewDecision.observation`. Only those two decide it: `Observation.product`
  is nullable, and an unidentified metabolite is the normal case in a
  degradation paper, so an unresolved product mention does not defer anything.
- If either is unresolved, `ReviewDecision.observation` stays null and the
  record sits in state `APPROVED_UNRESOLVED` (a `review_state` value), listed on
  an unresolved-mentions queue.
- **Promotion** happens when the enzyme and substrate mentions resolve: a
  `promote_approved_records` step creates the Observation, fills in
  `ReviewDecision.observation` on the most recent approving decision, and moves
  `review_state` to `APPROVED`.
- **Where the Observation's own fields come from** (builder-check resolution,
  my call — the paragraph above said only "creates the Observation"). The
  enzyme, substrate and product are read off the record's resolved mentions.
  Everything the reviewer judged rather than the model reported — `activity`
  above all, plus `negative_origin` when the result is negative, and any assay
  conditions — is supplied at approval time and stored on the decision as
  `ReviewDecision.intended_observation` (a JSONField). `ExtractedRecord` holds
  only the model's `activity_guess`, so without that field a deferred approval
  would lose the reviewer's verdict that a paper reports the enzyme as *tested
  and inactive*, and promotion would have no `activity` to write. Promotion
  defaults its observation fields from the latest approving decision's
  `intended_observation`; values passed at promotion time win over it, so a
  second look before promotion can still change the call.

This also makes §8.1's projection filter answerable. There is no FK from
`Observation` to its mentions, and imported and synthetic observations have no
mentions at all — so "mentions resolved" is not a graph-time query. The
Observation's existence *is* the proof that resolution happened, and the
projection filters on `is_current` and `activity` alone.

### 7.5 Validated observations

**`Observation`** — the validated dataset. This is the table the whole project
exists to fill.

| Field | Type | Notes |
|---|---|---|
| `enzyme` | FK(Enzyme, PROTECT) | |
| `substrate` | FK(Compound, PROTECT, related_name="observations_as_substrate") | |
| `product` | FK(Compound, null, PROTECT, related_name="observations_as_product") | |
| `activity` | CharField, choices=ActivityResult | ACTIVE / WEAK / INACTIVE / UNKNOWN |
| `activity_metric` | CharField, choices, blank | KCAT / KM / KCAT_KM / SPECIFIC_ACTIVITY / PERCENT_DEGRADATION / RELATIVE_ACTIVITY |
| `activity_value` | FloatField, null | |
| `activity_unit` | CharField(50), blank | As reported; not normalised |
| `ph` | FloatField, null | |
| `temperature_c` | FloatField, null | |
| `duration_minutes` | FloatField, null | |
| `conditions` | JSONField, default dict | Buffer, concentrations, anything else |
| `source` | CharField, choices=DataSource | LITERATURE / BRENDA / UNIPROT / SYNTHETIC |
| `negative_origin` | CharField, choices=NegativeOrigin, blank | See below |
| `paper` | FK(Paper, null, PROTECT) | Set for literature-derived rows |
| `extracted_record` | OneToOne(ExtractedRecord, null, PROTECT) | Null for imported and synthetic rows |
| `data_import` | FK(DataImport, null, PROTECT) | Set for imported rows |
| `external_ref` | CharField(100), blank | BRENDA record id |
| `is_current` | BooleanField, default True | False when superseded by re-review |

`ActivityResult` carries `UNKNOWN` so that a record whose activity could not be
determined is still storable and still traceable; such rows are excluded from
training and ranking by a manager method, not by deletion.

**`NegativeOrigin`** — the field the research question depends on:

- `REPORTED_INACTIVE` — the paper says it was tested and showed no activity.
- `REPORTED_WEAK` — tested, weak activity reported.
- `CURATED_NEGATIVE` — an external curated source records it as inactive.
- `SYNTHETIC_RANDOM` — generated by pairing an enzyme with a random
  non-observed substrate.
- `SYNTHETIC_DECOY` — generated by a similarity-aware decoy strategy.

**Weak results are their own class, not negatives.** `REAL_ONLY` in an
`EvaluationRun` means `INACTIVE` rows. `WEAK` observations are kept, reported in
the dashboard, and available as a third label or as a soft positive, but they do
not enter the negative set — synthetic negatives have no weak analogue, so
mixing them would muddy the one axis the project turns on. `REPORTED_WEAK` is
nonetheless **required** on every `WEAK` row, so the decision can be revisited
later without re-curating anything. A manager method, not a raw filter, defines
each label set; nothing else in the codebase hardcodes which activities count.

Constraints:

- `negative_origin` must be non-blank when `activity` is `INACTIVE` **or**
  `WEAK`, and blank when `activity` is `ACTIVE` or `UNKNOWN`.
  `CheckConstraint`.
- `source = SYNTHETIC` requires `negative_origin` to be one of the `SYNTHETIC_*`
  values, and forbids `paper` and `extracted_record`. `CheckConstraint`.
- `source = LITERATURE` requires `extracted_record` to be set. `CheckConstraint`.

Indexes: (`enzyme`, `substrate`), (`activity`, `source`), (`source`,
`negative_origin`), (`is_current`).

No uniqueness on (`enzyme`, `substrate`). Two papers reporting the same pair are
two observations — that is evidence, including contradictory evidence, and
collapsing it would lose information. Aggregation happens in the graph
projection.

**`DataImport`** — provenance for a batch from an external source.

`source` (choices=DataSource), `release` (CharField — "BRENDA 2026.1"),
`imported_at`, `imported_by` FK(User, null), `row_count`, `notes`,
`source_file` (FileField, blank), `parameters` (JSONField).

Re-running an import creates a new `DataImport`; the loader matches on
`external_ref` + source and updates rather than duplicating (FS §3.5:
"re-running the pipeline should not unnecessarily duplicate existing graph
data").

### 7.6 Representations and model registry

**`ModelVersion`** — the registry FS §4.4 asks for.

`kind` (EXTRACTION_LLM / PROTEIN_EMBEDDER / CHEM_FINGERPRINT / GRAPH_SCORER /
RERANKER), `name`, `version`, `artifact_path` (CharField — adapter or model file
in the file store), `parameters` (JSONField), `trained_at` (null), `metrics`
(JSONField), `is_active` (BooleanField), `notes`.

Unique together: (`kind`, `name`, `version`).

**`ProteinEmbedding`** — `enzyme` FK, `model_version` FK, `dim`,
`vector_path` (CharField — `.npy` in the file store), `created_at`.
Unique together: (`enzyme`, `model_version`). The vector itself is not a
Postgres column; a 1280-float ESM-2 vector per enzyme belongs in the file store,
and pgvector is not a dependency this project needs.

**`CompoundFingerprint`** — `compound` FK, `fingerprint_type` (e.g.
`morgan_r2_2048`), `bits` (BinaryField — these are small and fixed-size, so they
do live in the row), `rdkit_version`.
Unique together: (`compound`, `fingerprint_type`).

### 7.7 Prediction and evaluation

**`PredictionRequest`** — a user's target transformation (FS §3.10).

`requested_by` FK(User), `target_substrate` FK(Compound, **null**, PROTECT),
`target_substrate_text` (CharField — what they typed, before resolution),
`target_product` FK(Compound, null), `ec_constraint` (CharField, blank),
`top_k` (default 50), `status`, `celery_task_id`, `started_at`, `finished_at`,
`error_message`, `graph_config` (JSONField — which scoring strategy and
thresholds), `model_version` FK (null — the reranker, if used).

**An unresolved target is a valid request** (builder-check resolution, my call).
A researcher types a name or a SMILES; the request is created with
`target_substrate_text` filled and `target_substrate` null, in status
`RESOLVING`. Resolution then either matches an existing `Compound`, or parses a
SMILES with RDKit and creates one (`source=COMPUTED`), or fails and the request
ends `FAILED` with a message naming the problem. `status` therefore carries
`RESOLVING` alongside PENDING / RUNNING / SUCCEEDED / FAILED. Nothing is ranked
until `target_substrate` is set — a `CheckConstraint` requires it non-null when
status is `SUCCEEDED`.

**`CandidateResult`** — one ranked enzyme.

`request` FK, `rank` (int), `enzyme` FK(PROTECT), `score` (float),
`score_components` (JSONField — graph score, protein similarity, chemical
similarity, reranker score, kept separately so the UI can explain a ranking).

Unique together: (`request`, `rank`) and (`request`, `enzyme`).

**`CandidateEvidence`** — the traceability link of FS §3.14.

`candidate_result` FK, `observation` FK(PROTECT), `relation` (CharField —
`same_substrate`, `similar_substrate`, `similar_enzyme`, `shared_ec`),
`weight` (float, null).

This is what lets a user click a ranked enzyme and read the actual papers behind
it.

**`EvaluationRun`** — the research-question comparison (FS §2.3.5).

`name`, `description`, `negatives_used` (choices: SYNTHETIC_ONLY / REAL_ONLY /
COMBINED / NONE), `model_version` FK (null), `split_strategy` (CharField —
e.g. `enzyme_cluster_holdout`), `parameters` (JSONField), `metrics` (JSONField —
MRR, hits@k, AUC, precision@k), `observation_count`, `created_at`.

`negatives_used` is the axis the whole comparison turns on, so it is a column
rather than a key inside `parameters`: the dashboard groups by it.

**`DatasetSnapshot`** (builder-check resolution, my call — this was missing and
would have been expensive to retrofit). The validated dataset keeps changing
underneath: new approvals, re-reviews flipping `is_current`, regenerated
synthetic negatives. As first drafted, an earlier `EvaluationRun`'s numbers
could not be reproduced or re-split, which is fatal for the headline claim.

`name`, `created_at`, `created_by` FK(User, null), `description`,
`observation_ids` — and the observations themselves through
`SnapshotMembership` (`snapshot` FK, `observation` FK(PROTECT), `split`
(TRAIN / VALIDATION / TEST / HELD_OUT)).

`EvaluationRun` gains `snapshot` FK(DatasetSnapshot, PROTECT). Every run cites
exactly the rows it used and the split each row fell in, so a result is
reproducible and two runs over different negative sets can be shown to share the
same positives.

**A snapshot is filtered at creation, and consumers must not re-filter it on
`is_current`** (builder-check resolution, my call). `SnapshotMembership` keeps
a cited row undeletable but not unchangeable: promoting a rerun flips
`is_current` on a row an old snapshot already cites. Re-applying `.current()`
inside a snapshot would therefore make an old run irreproducible by
construction, which is the one thing snapshots exist to prevent. So whoever
builds the snapshot applies `.current()` and whatever else the experiment
wants; from then on membership *is* the filter. Note that §8.1's graph
projection filter is a different question — the graph projects the live
dataset, not a snapshot, so it does filter on `is_current`.

Synthetic negatives are **generated once per snapshot and reused**, not
regenerated per run. Regenerating them per run would mean the synthetic and
combined arms differ by more than the one variable under test.

## 8. The Neo4j graph

The graph is a **projection**, never a source of truth. Every node carries
`pg_id` (the Postgres primary key) and `source`, and the constructor uses
`MERGE` on `pg_id` so re-running is idempotent.

**Nodes**

- `(:Enzyme {pg_id, uniprot_accession, ec_number, name, source})`
- `(:Compound {pg_id, inchikey, canonical_smiles, name, source})`
- `(:Organism {pg_id, name, taxon_id})`
- `(:ECClass {code, description})`
- `(:Paper {pg_id, doi, title, year})`
- `(:Observation {pg_id, activity, source, negative_origin, ph, temperature_c})`

**Relationships**

- `(:Observation)-[:USED_ENZYME]->(:Enzyme)`
- `(:Observation)-[:USED_SUBSTRATE]->(:Compound)`
- `(:Observation)-[:PRODUCED]->(:Compound)`
- `(:Observation)-[:REPORTED_IN]->(:Paper)`
- `(:Enzyme)-[:TESTED_ON {activity, source, observation_count, best_activity}]->(:Compound)`
  — the aggregated edge traversal and link prediction actually run over
- `(:Enzyme)-[:SIMILAR_TO {cosine, model_version}]->(:Enzyme)`
- `(:Compound)-[:SIMILAR_TO {tanimoto, fingerprint_type}]->(:Compound)`
- `(:Enzyme)-[:FROM_ORGANISM]->(:Organism)`
- `(:Enzyme)-[:HAS_EC]->(:ECClass)`

Both the reified `:Observation` node and the aggregated `:TESTED_ON` edge exist
on purpose: the node keeps per-experiment evidence and conflicting reports, and
the edge keeps traversal queries fast and simple. The edge is derived from the
nodes and is always rebuilt, never hand-edited.

Negative observations are first-class in the graph. `:TESTED_ON` carries
`activity`, so a query can use, exclude, or weight inactive evidence — which is
what makes the synthetic-vs-real negatives comparison expressible in Cypher and
not only in the ML step.

**Constraints and indexes:** uniqueness on `pg_id` per label, plus indexes on
`Enzyme.uniprot_accession`, `Enzyme.ec_number`, `Compound.inchikey`.

### 8.1 Sync

- **Incremental:** approving a record fires a Celery task that upserts the new
  `Observation` and its entities into the graph.
- **Full rebuild:** `python manage.py rebuild_graph` drops and reprojects
  everything from Postgres. This must always be safe to run, and CI-adjacent
  developer docs should say so.
- **Audit:** `GraphSyncLog` (`started_at`, `finished_at`, `mode`
  (INCREMENTAL / FULL), `nodes_written`, `relationships_written`, `status`,
  `error_message`). When Postgres and Neo4j disagree, Postgres wins and a
  rebuild fixes it.

Only observations whose enzyme and substrate mentions are resolved, whose
`is_current` is true, and whose activity is not `UNKNOWN` are projected.

## 9. The pipeline in terms of these tables

1. Upload → `Paper` (dedupe on `sha256`).
2. `IngestionJob` → `DocumentChunk` rows with page and offset anchors.
3. `ExtractionRun` → `ExtractedRecord` + `EvidenceSnippet` rows, plus
   `EnzymeMention` / `CompoundMention`, all `review_state=PENDING`.
4. Reviewer acts → `ReviewDecision`. If the enzyme and substrate mentions are
   resolved to canonical rows, the same transaction creates an `Observation`
   with `source=LITERATURE` and a `negative_origin` if inactive or weak.
   Otherwise the record waits in `APPROVED_UNRESOLVED` until promotion (§7.4).
5. `DataImport` seeds the canonical `Enzyme` / `Compound` tables from BRENDA and
   UniProt dumps *before* review begins, and brings curated rows in as
   `Observation`s with their own `source` and `external_ref`.
6. Synthetic negatives are generated as `Observation`s with `source=SYNTHETIC`
   and a `SYNTHETIC_*` origin — same table, so a single query picks whichever
   negative set an experiment wants.
7. `ProteinEmbedding` and `CompoundFingerprint` are computed per
   `ModelVersion`.
8. The graph constructor projects it all into Neo4j.
9. `PredictionRequest` → `CandidateResult` + `CandidateEvidence`.
10. `EvaluationRun` records each negatives configuration and its metrics.

## 10. Decisions left to the builder

- Exact `max_length` values and `verbose_name` strings.
- Whether `Mention` is one concrete table with a generic relation or two
  concrete tables from an abstract base. The design assumes **two concrete
  tables**; a builder who finds that painful may consolidate, but must keep
  `resolved_to` type-safe.
- Chunking strategy inside `IngestionJob` (size, overlap, section filtering).
- Whether `conditions` JSON gets a JSON Schema validator now or later.
- DRF serializer and viewset layout.
- The specific Cypher for candidate discovery.
- Whether `GraphSyncLog` needs per-entity detail or just counts.

## 10a. Known project risk: BRENDA access

BRENDA access is **not secured yet**, and this is a dependency rather than a
field-level detail. Pipeline step 5, the `CURATED_NEGATIVE` origin and the
pre-seeding of canonical entities all assume a local import with stable record
ids. If BRENDA cannot be stored locally, or turns out to supply no inactive
entries, then `CURATED_NEGATIVE` has no data source and the real-negatives arm
of the comparison rests entirely on literature extraction — which is the
`Insufficient Experimental Data` risk already in the proposal's risk register.

Mitigation baked into the schema: `DataSource` is an enum and `DataImport` is
source-agnostic, so another curated source slots in without a schema change.
`external_ref` is a plain CharField rather than anything BRENDA-shaped. The
builder should not block on BRENDA; seed from UniProt (freely available) first
and treat the curated-observation import as a separate, later task.

## 11. Open questions for later

- Should an `Observation` support multiple substrates (a cocktail assay)? Not
  modelled; if real papers demand it, a through-table replaces the FK.
- Whether BRENDA licensing allows storing records locally — see §10a, now
  tracked as a project risk rather than a deferred question.
- Inter-reviewer agreement: with two students reviewing, is a second
  `ReviewDecision` on the same record for agreement measurement worth the
  curation time?
