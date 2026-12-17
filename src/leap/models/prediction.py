"""Prediction requests and the ranked enzymes they return.

A researcher names a pollutant; LEAP answers with a ranked list of enzymes
worth testing. `CandidateEvidence` links each ranked enzyme back to the
observations behind it, so a user can read the papers instead of trusting a
bare score, and `score_components` keeps each part of the score apart so the
interface can say why an enzyme ranked where it did.
"""

from django.conf import settings
from django.db import models

from .base import TimeStamped
from .entities import Compound, Enzyme
from .enums import PredictionStatus
from .observations import Observation
from .representations import ModelVersion


class PredictionRequest(TimeStamped):
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    # Empty until the typed text (a name or a SMILES string) is resolved to a
    # compound, and resolution can fail, so a new request has no target yet.
    target_substrate = models.ForeignKey(
        Compound, null=True, blank=True, on_delete=models.PROTECT
    )
    target_substrate_text = models.CharField(max_length=300)
    target_product = models.ForeignKey(
        Compound,
        null=True, blank=True,
        on_delete=models.PROTECT,
        related_name="prediction_targets",
    )
    ec_constraint = models.CharField(max_length=20, blank=True)
    top_k = models.PositiveIntegerField(default=50)
    status = models.CharField(
        max_length=20,
        choices=PredictionStatus.choices,
        default=PredictionStatus.RESOLVING,
    )
    celery_task_id = models.CharField(max_length=100, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    error_message = models.TextField(blank=True)
    graph_config = models.JSONField(default=dict)
    model_version = models.ForeignKey(
        ModelVersion, null=True, blank=True, on_delete=models.PROTECT
    )

    class Meta:
        constraints = [
            # A request cannot succeed without a resolved target.
            models.CheckConstraint(
                condition=~models.Q(status=PredictionStatus.SUCCEEDED)
                | models.Q(target_substrate__isnull=False),
                name="prediction_succeeded_needs_target",
            ),
        ]

    def __str__(self):
        return f"{self.target_substrate_text} ({self.status})"


class CandidateResult(TimeStamped):
    request = models.ForeignKey(
        PredictionRequest, on_delete=models.CASCADE, related_name="results"
    )
    rank = models.PositiveIntegerField()
    enzyme = models.ForeignKey(Enzyme, on_delete=models.PROTECT)
    score = models.FloatField()
    score_components = models.JSONField(default=dict)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["request", "rank"], name="candidate_rank_unique_per_request"
            ),
            models.UniqueConstraint(
                fields=["request", "enzyme"],
                name="candidate_enzyme_unique_per_request",
            ),
        ]
        ordering = ["request", "rank"]

    def __str__(self):
        return f"#{self.rank} {self.enzyme}"


class CandidateEvidence(TimeStamped):
    candidate_result = models.ForeignKey(
        CandidateResult, on_delete=models.CASCADE, related_name="evidence"
    )
    observation = models.ForeignKey(Observation, on_delete=models.PROTECT)
    relation = models.CharField(max_length=30)
    weight = models.FloatField(null=True, blank=True)

    def __str__(self):
        return f"{self.relation} evidence for {self.candidate_result}"
