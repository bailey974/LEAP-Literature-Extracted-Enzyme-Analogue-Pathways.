"""Shared builders for tests.

Each builder takes keyword overrides and fills every other field with a
sensible default. Fields that carry a uniqueness constraint get a fresh value
on every call, so tests only pass the values they care about.
"""

import itertools
import uuid

from django.contrib.auth import get_user_model

from leap.models import ChunkKind, DocumentChunk, IngestionJob, JobStatus, Paper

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
