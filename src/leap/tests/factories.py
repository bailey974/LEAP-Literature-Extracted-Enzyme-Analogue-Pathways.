"""Shared builders for tests.

Each builder takes keyword overrides and fills every other field with a
sensible default. Fields that carry a uniqueness constraint get a fresh value
on every call, so tests only pass the values they care about.
"""

import itertools
import uuid

from django.contrib.auth import get_user_model

from leap.models import (
    ActivityResult,
    CandidateEvidence,
    CandidateResult,
    ChunkKind,
    DataImport,
    Compound,
    CompoundFingerprint,
    CompoundMention,
    DatasetSnapshot,
    DataSource,
    DocumentChunk,
    Enzyme,
    EnzymeMention,
    EvaluationRun,
    EvidenceSnippet,
    ExtractedRecord,
    ExtractionRun,
    IngestionJob,
    JobStatus,
    ModelKind,
    ModelVersion,
    NegativeOrigin,
    NegativesUsed,
    Observation,
    Organism,
    Paper,
    PredictionRequest,
    ProteinEmbedding,
    SnapshotMembership,
    SplitKind,
)

_counter = itertools.count(1)


def make_user(**overrides):
    n = next(_counter)
    fields = {"username": f"researcher{n}"}
    fields.update(overrides)
    return get_user_model().objects.create(**fields)


def make_paper(**overrides):
    n = next(_counter)
    fields = {
        "title": f"Test paper {n}",
        "doi": f"10.1000/test.{n}",
        "pdf": f"papers/test-{n}.pdf",
        "sha256": uuid.uuid4().hex + uuid.uuid4().hex,
    }
    fields.update(overrides)
    if "uploaded_by" not in fields:
        fields["uploaded_by"] = make_user()
    return Paper.objects.create(**fields)


def make_ingestion_job(**overrides):
    fields = {"parser": "pymupdf", "status": JobStatus.SUCCEEDED}
    fields.update(overrides)
    if "paper" not in fields:
        fields["paper"] = make_paper()
    return IngestionJob.objects.create(**fields)


def make_chunk(**overrides):
    """Build a chunk. Defaults to chunk 0 of a fresh job on a fresh paper.

    char_start/char_end are offsets into the job's full_text. Pass `paper`
    or `ingestion_job` to attach to existing rows; if only a job is given,
    the chunk uses that job's paper.
    """
    fields = {
        "ordinal": 0,
        "page_start": 1,
        "page_end": 1,
        "char_start": 0,
        "char_end": 11,
        "text": "Test chunk.",
        "kind": ChunkKind.TEXT,
    }
    fields.update(overrides)
    if "ingestion_job" not in fields:
        job_kwargs = {"paper": fields["paper"]} if "paper" in fields else {}
        fields["ingestion_job"] = make_ingestion_job(**job_kwargs)
    if "paper" not in fields:
        fields["paper"] = fields["ingestion_job"].paper
    return DocumentChunk.objects.create(**fields)


def make_extraction_run(**overrides):
    """Build a succeeded extraction run on a fresh paper and model version."""
    fields = {"prompt_version": "v1", "status": JobStatus.SUCCEEDED}
    fields.update(overrides)
    if "paper" not in fields:
        fields["paper"] = make_paper()
    if "model_version" not in fields:
        n = next(_counter)
        fields["model_version"] = ModelVersion.objects.create(
            name=f"qwen-test-{n}", kind=ModelKind.EXTRACTION_LLM, version="1"
        )
    return ExtractionRun.objects.create(**fields)


def make_extracted_record(**overrides):
    """Build a pending record. The paper comes from the run unless given.

    match_key is left empty so save() derives it.
    """
    fields = {
        "enzyme_text": "laccase A",
        "substrate_text": "bisphenol A",
        "activity_text": "no activity detected",
    }
    fields.update(overrides)
    if "extraction_run" not in fields:
        run_kwargs = {"paper": fields["paper"]} if "paper" in fields else {}
        fields["extraction_run"] = make_extraction_run(**run_kwargs)
    if "paper" not in fields:
        fields["paper"] = fields["extraction_run"].paper
    return ExtractedRecord.objects.create(**fields)


def make_snippet(**overrides):
    """Build an evidence snippet. char_start/char_end are chunk-relative.

    The default quote is the whole of the default chunk text. The record is
    built on the chunk's paper unless one is given.
    """
    fields = {
        "field_name": "activity_text",
        "quote": "Test chunk.",
        "page": 1,
        "char_start": 0,
        "char_end": 11,
    }
    fields.update(overrides)
    if "chunk" not in fields:
        fields["chunk"] = make_chunk()
    if "extracted_record" not in fields:
        fields["extracted_record"] = make_extracted_record(
            paper=fields["chunk"].paper
        )
    return EvidenceSnippet.objects.create(**fields)


def make_organism(**overrides):
    n = next(_counter)
    fields = {"name": f"Test organism {n}"}
    fields.update(overrides)
    return Organism.objects.create(**fields)


def make_enzyme(**overrides):
    """Build an enzyme identified by a fresh UniProt accession.

    Pass `uniprot_accession=None` with a `name` and `organism` to build one
    identified by name and organism instead.
    """
    n = next(_counter)
    fields = {
        "uniprot_accession": f"P{n:05d}",
        "name": f"Test laccase {n}",
        "source": DataSource.UNIPROT,
    }
    fields.update(overrides)
    return Enzyme.objects.create(**fields)


def make_compound(**overrides):
    """Build a compound with a fresh InChIKey (27 characters).

    Pass `inchikey=None` for a name-only compound.
    """
    n = next(_counter)
    fields = {
        "inchikey": f"TESTKEY{n:013d}-UHFFFAOYSA-N",
        "name": f"Test compound {n}",
        "source": DataSource.LITERATURE,
    }
    fields.update(overrides)
    return Compound.objects.create(**fields)


def _mention_fields(overrides, default_text):
    """Shared defaults for the two mention builders.

    The paper comes from the record when one is given, else a fresh paper.
    An entity is only created when `resolved_to` is absent, so pass
    `resolved_to=None` to get an unresolved mention.
    """
    fields = {"surface_text": default_text}
    fields.update(overrides)
    if "paper" not in fields:
        record = fields.get("extracted_record")
        fields["paper"] = record.paper if record else make_paper()
    return fields


def make_enzyme_mention(**overrides):
    """Build an enzyme mention, resolved to a fresh enzyme by default.

    Pass `resolved_to=None` for an unresolved one. Pass `extracted_record` to
    attach it; it then shows up as `record.enzymementions`.
    """
    fields = _mention_fields(overrides, "laccase from Trametes versicolor")
    if "resolved_to" not in fields:
        fields["resolved_to"] = make_enzyme()
    return EnzymeMention.objects.create(**fields)


def make_compound_mention(**overrides):
    """Build a compound mention, resolved to a fresh compound by default.

    Pass `resolved_to=None` for an unresolved one. Pass `extracted_record` to
    attach it; it then shows up as `record.compoundmentions`.
    """
    fields = _mention_fields(overrides, "bisphenol A")
    if "resolved_to" not in fields:
        fields["resolved_to"] = make_compound()
    return CompoundMention.objects.create(**fields)


def make_record_with_mentions(
    enzyme_resolved=True, substrate_resolved=True, **overrides
):
    """Build a record with one enzyme mention and one substrate mention.

    Each mention's surface text is the record's own `enzyme_text` or
    `substrate_text`, as the extraction pipeline writes them, so approval can
    tell which entity backs which field. Pass `enzyme_resolved=False` or
    `substrate_resolved=False` for a record that cannot be promoted yet;
    other keywords go to `make_extracted_record`.
    """
    record = make_extracted_record(**overrides)
    make_enzyme_mention(
        surface_text=record.enzyme_text,
        paper=record.paper,
        extracted_record=record,
        resolved_to=make_enzyme() if enzyme_resolved else None,
    )
    make_compound_mention(
        surface_text=record.substrate_text,
        paper=record.paper,
        extracted_record=record,
        resolved_to=make_compound() if substrate_resolved else None,
    )
    return record


def resolve_mentions(record):
    """Point every unresolved mention on a record at a fresh entity."""
    for mention in record.enzymementions.filter(resolved_to=None):
        mention.resolved_to = make_enzyme()
        mention.save()
    for mention in record.compoundmentions.filter(resolved_to=None):
        mention.resolved_to = make_compound()
        mention.save()


def make_data_import(**overrides):
    """Build a bulk-import record, a BRENDA release by default."""
    n = next(_counter)
    fields = {"source": DataSource.BRENDA, "release": f"2024.{n}"}
    fields.update(overrides)
    return DataImport.objects.create(**fields)


def make_observation(**overrides):
    """Build an observation that satisfies every constraint by default.

    The default is an active literature row. Because a literature row must
    cite an extracted record, one is created (and the paper taken from it)
    unless `extracted_record` is given. Common shapes:

    - literature row: `make_observation()`, or pass `extracted_record=`
    - synthetic negative: `make_observation(source=DataSource.SYNTHETIC)`,
      which defaults to an inactive row with origin SYNTHETIC_RANDOM and no
      paper or record
    - curated import row: `make_observation(source=DataSource.BRENDA,
      data_import=make_data_import())`, with no record needed

    negative_origin follows the activity (inactive or weak get a REPORTED_*
    origin, active or unknown get none) unless given. Pass it explicitly,
    including `negative_origin=""`, to build a row a constraint should refuse.
    """
    fields = {
        "enzyme": None,
        "substrate": None,
        "activity": ActivityResult.ACTIVE,
        "source": DataSource.LITERATURE,
    }
    fields.update(overrides)
    if fields["enzyme"] is None:
        fields["enzyme"] = make_enzyme()
    if fields["substrate"] is None:
        fields["substrate"] = make_compound()

    if fields["source"] == DataSource.SYNTHETIC:
        if "activity" not in overrides:
            fields["activity"] = ActivityResult.INACTIVE
        fields.setdefault("negative_origin", NegativeOrigin.SYNTHETIC_RANDOM)
    else:
        reported = {
            ActivityResult.INACTIVE: NegativeOrigin.REPORTED_INACTIVE,
            ActivityResult.WEAK: NegativeOrigin.REPORTED_WEAK,
        }
        fields.setdefault("negative_origin", reported.get(fields["activity"], ""))

    if fields["source"] == DataSource.LITERATURE:
        if "extracted_record" not in fields:
            paper_kwargs = {"paper": fields["paper"]} if "paper" in fields else {}
            fields["extracted_record"] = make_extracted_record(**paper_kwargs)
        record = fields["extracted_record"]
        if "paper" not in fields and record is not None:
            fields["paper"] = record.paper
    return Observation.objects.create(**fields)


def make_model_version(**overrides):
    """Build a protein-embedder model version with a fresh name."""
    n = next(_counter)
    fields = {
        "kind": ModelKind.PROTEIN_EMBEDDER,
        "name": f"esm2-test-{n}",
        "version": "1",
    }
    fields.update(overrides)
    return ModelVersion.objects.create(**fields)


def make_protein_embedding(**overrides):
    """Build an embedding of a fresh enzyme by a fresh embedder version.

    Only the path to the vector is stored; no file is written.
    """
    n = next(_counter)
    fields = {"dim": 1280, "vector_path": f"embeddings/test-{n}.npy"}
    fields.update(overrides)
    if "enzyme" not in fields:
        fields["enzyme"] = make_enzyme()
    if "model_version" not in fields:
        fields["model_version"] = make_model_version()
    return ProteinEmbedding.objects.create(**fields)


def make_compound_fingerprint(**overrides):
    """Build a Morgan fingerprint of a fresh compound."""
    fields = {
        "fingerprint_type": "morgan2",
        "bits": b"",
        "rdkit_version": "2024.03.1",
    }
    fields.update(overrides)
    if "compound" not in fields:
        fields["compound"] = make_compound()
    return CompoundFingerprint.objects.create(**fields)


def make_prediction_request(**overrides):
    """Build a request still being resolved, with only typed text."""
    n = next(_counter)
    fields = {"target_substrate_text": f"test pollutant {n}"}
    fields.update(overrides)
    if "requested_by" not in fields:
        fields["requested_by"] = make_user()
    return PredictionRequest.objects.create(**fields)


def make_candidate_result(**overrides):
    """Build a ranked result in a fresh request, for a fresh enzyme."""
    fields = {"rank": 1, "score": 0.5}
    fields.update(overrides)
    if "request" not in fields:
        fields["request"] = make_prediction_request()
    if "enzyme" not in fields:
        fields["enzyme"] = make_enzyme()
    return CandidateResult.objects.create(**fields)


def make_candidate_evidence(**overrides):
    """Build one piece of evidence tying a fresh result to a fresh observation."""
    fields = {"relation": "direct", "weight": 1.0}
    fields.update(overrides)
    if "candidate_result" not in fields:
        fields["candidate_result"] = make_candidate_result()
    if "observation" not in fields:
        fields["observation"] = make_observation()
    return CandidateEvidence.objects.create(**fields)


def make_snapshot(**overrides):
    """Build an empty dataset snapshot with a fresh name."""
    n = next(_counter)
    fields = {"name": f"snapshot-{n}"}
    fields.update(overrides)
    return DatasetSnapshot.objects.create(**fields)


def make_snapshot_membership(**overrides):
    """Put a fresh observation in a fresh snapshot, in the train split."""
    fields = {"split": SplitKind.TRAIN}
    fields.update(overrides)
    if "snapshot" not in fields:
        fields["snapshot"] = make_snapshot()
    if "observation" not in fields:
        fields["observation"] = make_observation()
    return SnapshotMembership.objects.create(**fields)


def make_evaluation_run(**overrides):
    """Build a run over a fresh snapshot, using combined negatives."""
    n = next(_counter)
    fields = {"name": f"run-{n}", "negatives_used": NegativesUsed.COMBINED}
    fields.update(overrides)
    if "snapshot" not in fields:
        fields["snapshot"] = make_snapshot()
    return EvaluationRun.objects.create(**fields)
