from django.db import models

from .base import TimeStamped, normalise_text
from .enums import ActivityResult, JobStatus, ReviewState
from .papers import DocumentChunk, Paper
from .representations import ModelVersion


class ExtractionRun(TimeStamped):
    """One pass of the LLM over one paper."""

    paper = models.ForeignKey(Paper, on_delete=models.CASCADE)
    model_version = models.ForeignKey(ModelVersion, on_delete=models.PROTECT)
    prompt_version = models.CharField(max_length=50)
    status = models.CharField(
        max_length=20, choices=JobStatus.choices, default=JobStatus.PENDING
    )
    celery_task_id = models.CharField(max_length=255, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    error_message = models.TextField(blank=True)
    records_created = models.PositiveIntegerField(default=0)
    raw_response = models.TextField(blank=True)

    def __str__(self):
        return f"{self.paper} ({self.model_version}, {self.prompt_version})"


class ExtractedRecord(TimeStamped):
    """A candidate experiment exactly as the model reported it.

    Immutable apart from review_state. Reviewer corrections are stored
    elsewhere so the model's original guess stays available for measuring
    extraction accuracy.
    """

    extraction_run = models.ForeignKey(ExtractionRun, on_delete=models.PROTECT)
    paper = models.ForeignKey(Paper, on_delete=models.CASCADE)
    enzyme_text = models.CharField(max_length=300)
    substrate_text = models.CharField(max_length=300)
    product_text = models.CharField(max_length=300, blank=True)
    organism_text = models.CharField(max_length=200, blank=True)
    activity_text = models.CharField(max_length=100)
    activity_guess = models.CharField(
        max_length=20, choices=ActivityResult.choices, blank=True
    )
    conditions_raw = models.JSONField(default=dict)
    model_confidence = models.FloatField(null=True, blank=True)
    # Lets a later run over the same paper be recognised as repeating this
    # experiment. See build_match_key.
    match_key = models.CharField(max_length=650, db_index=True)
    review_state = models.CharField(
        max_length=30, choices=ReviewState.choices, default=ReviewState.PENDING
    )

    class Meta:
        indexes = [
            models.Index(
                fields=["review_state", "created_at"], name="record_state_created_idx"
            ),
            models.Index(fields=["paper"], name="record_paper_idx"),
        ]

    @staticmethod
    def build_match_key(paper_id: int, enzyme_text: str, substrate_text: str) -> str:
        return (
            f"{paper_id}|{normalise_text(enzyme_text)}"
            f"|{normalise_text(substrate_text)}"
        )

    def save(self, *args, **kwargs):
        if not self.match_key:
            self.match_key = self.build_match_key(
                self.paper_id, self.enzyme_text, self.substrate_text
            )
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.enzyme_text} on {self.substrate_text}"


class EvidenceSnippet(TimeStamped):
    """The sentence in a paper that supports one field of a record."""

    extracted_record = models.ForeignKey(ExtractedRecord, on_delete=models.CASCADE)
    chunk = models.ForeignKey(DocumentChunk, on_delete=models.PROTECT)
    field_name = models.CharField(max_length=50)
    quote = models.TextField()
    page = models.PositiveSmallIntegerField()
    # Offsets into chunk.text (chunk-relative), unlike DocumentChunk's own
    # offsets, which point into IngestionJob.full_text.
    char_start = models.PositiveIntegerField()
    char_end = models.PositiveIntegerField()

    def offsets_match_quote(self) -> bool:
        return self.chunk.text[self.char_start : self.char_end] == self.quote

    def __str__(self):
        return f"{self.field_name} on record {self.extracted_record_id}"
