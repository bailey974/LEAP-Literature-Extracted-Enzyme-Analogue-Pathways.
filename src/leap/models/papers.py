from django.conf import settings
from django.db import models

from .base import TimeStamped
from .enums import ChunkKind, JobStatus


class Paper(TimeStamped):
    """An uploaded scientific paper and its bibliographic details.

    Jobs, chunks, runs and records all CASCADE from here, but a paper that has
    been extracted is effectively PROTECTed all the same: the delete collector
    gathers the `ExtractionRun` rows and the `ExtractedRecord` rows together,
    and `ExtractedRecord.extraction_run` is PROTECT, so the delete raises
    `ProtectedError` even though nothing on the path from `Paper` says so. In
    practice only a paper nothing has read yet can be deleted -- which is the
    behaviour we want, since a reviewed record is evidence.
    """

    title = models.CharField(max_length=500)
    # null, not "", for a missing DOI: unique blank strings would collide.
    doi = models.CharField(max_length=255, null=True, blank=True, unique=True)
    authors = models.TextField(blank=True)
    journal = models.CharField(max_length=300, blank=True)
    year = models.PositiveSmallIntegerField(null=True, blank=True)
    abstract = models.TextField(blank=True)
    external_id = models.CharField(max_length=100, blank=True)
    source_url = models.URLField(blank=True)
    pdf = models.FileField(upload_to="papers/")
    sha256 = models.CharField(max_length=64, unique=True)
    page_count = models.PositiveSmallIntegerField(null=True, blank=True)
    license_note = models.CharField(max_length=300, blank=True)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)

    def __str__(self):
        return self.title


class IngestionJob(TimeStamped):
    """One parse of a paper's PDF.

    full_text lives here, not on Paper, so re-ingesting with another parser
    keeps both versions of the text.
    """

    paper = models.ForeignKey(Paper, on_delete=models.CASCADE)
    status = models.CharField(
        max_length=20, choices=JobStatus.choices, default=JobStatus.PENDING
    )
    celery_task_id = models.CharField(max_length=255, blank=True)
    parser = models.CharField(max_length=50)
    parser_version = models.CharField(max_length=50, blank=True)
    full_text = models.TextField(blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    error_message = models.TextField(blank=True)
    chunk_count = models.PositiveIntegerField(default=0)

    def __str__(self):
        return f"{self.paper} ({self.parser}, {self.status})"


class DocumentChunk(TimeStamped):
    """A slice of an ingestion job's text, small enough for the LLM."""

    paper = models.ForeignKey(Paper, on_delete=models.CASCADE)
    ingestion_job = models.ForeignKey(IngestionJob, on_delete=models.CASCADE)
    ordinal = models.PositiveIntegerField()
    section_label = models.CharField(max_length=200, blank=True)
    page_start = models.PositiveSmallIntegerField()
    page_end = models.PositiveSmallIntegerField()
    # Offsets into ingestion_job.full_text (document-relative), not into
    # this chunk's own text.
    char_start = models.PositiveIntegerField()
    char_end = models.PositiveIntegerField()
    text = models.TextField()
    kind = models.CharField(
        max_length=20, choices=ChunkKind.choices, default=ChunkKind.TEXT
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["ingestion_job", "ordinal"],
                name="uniq_documentchunk_job_ordinal",
            )
        ]
        indexes = [
            models.Index(fields=["paper", "ordinal"], name="chunk_paper_ordinal_idx")
        ]

    def __str__(self):
        return f"{self.paper_id} chunk {self.ordinal}"
