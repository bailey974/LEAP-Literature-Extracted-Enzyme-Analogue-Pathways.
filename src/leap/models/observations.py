"""The observation table: one reported enzyme-on-substrate experiment.

Every row records where it came from. `source` and `negative_origin` are what
let the project compare models trained on real negatives against models
trained on synthetic ones, so the constraints below make a row with unclear
provenance impossible to store.
"""

from django.conf import settings
from django.db import models

from leap.querysets import ObservationQuerySet

from .base import TimeStamped
from .entities import Compound, Enzyme
from .enums import (
    ActivityMetric,
    ActivityResult,
    DataSource,
    NegativeOrigin,
)
from .extraction import ExtractedRecord
from .papers import Paper


class DataImport(TimeStamped):
    """One bulk load from an outside source, such as a BRENDA release."""

    source = models.CharField(max_length=20, choices=DataSource.choices)
    release = models.CharField(max_length=100)
    imported_at = models.DateTimeField(null=True, blank=True)
    imported_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT
    )
    row_count = models.PositiveIntegerField(default=0)
    notes = models.TextField(blank=True)
    source_file = models.FileField(upload_to="imports/", blank=True)
    parameters = models.JSONField(default=dict)

    def __str__(self):
        return f"{self.source} {self.release}"


class Observation(TimeStamped):
    enzyme = models.ForeignKey(Enzyme, on_delete=models.PROTECT)
    substrate = models.ForeignKey(
        Compound, on_delete=models.PROTECT, related_name="observations_as_substrate"
    )
    product = models.ForeignKey(
        Compound,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="observations_as_product",
    )
    activity = models.CharField(max_length=20, choices=ActivityResult.choices)
    activity_metric = models.CharField(
        max_length=30, choices=ActivityMetric.choices, blank=True
    )
    activity_value = models.FloatField(null=True, blank=True)
    activity_unit = models.CharField(max_length=50, blank=True)
    ph = models.FloatField(null=True, blank=True)
    temperature_c = models.FloatField(null=True, blank=True)
    duration_minutes = models.FloatField(null=True, blank=True)
    conditions = models.JSONField(default=dict)
    source = models.CharField(max_length=20, choices=DataSource.choices)
    negative_origin = models.CharField(
        max_length=30, choices=NegativeOrigin.choices, blank=True
    )
    paper = models.ForeignKey(Paper, null=True, blank=True, on_delete=models.PROTECT)
    extracted_record = models.OneToOneField(
        ExtractedRecord, null=True, blank=True, on_delete=models.PROTECT
    )
    data_import = models.ForeignKey(
        DataImport, null=True, blank=True, on_delete=models.PROTECT
    )
    external_ref = models.CharField(max_length=100, blank=True)
    is_current = models.BooleanField(default=True)

    objects = ObservationQuerySet.as_manager()

    # Deliberately no uniqueness on (enzyme, substrate): two papers reporting
    # the same pair are two pieces of evidence, even when they disagree.
    class Meta:
        indexes = [
            models.Index(fields=["enzyme", "substrate"]),
            models.Index(fields=["activity", "source"]),
            models.Index(fields=["source", "negative_origin"]),
            models.Index(fields=["is_current"]),
        ]
        constraints = [
            # negative_origin is "" rather than NULL when absent. Inactive and
            # weak rows must say where the negative came from; active and
            # unknown rows must not claim one.
            models.CheckConstraint(
                condition=(
                    models.Q(
                        activity__in=[ActivityResult.INACTIVE, ActivityResult.WEAK]
                    )
                    & ~models.Q(negative_origin="")
                )
                | (
                    models.Q(
                        activity__in=[ActivityResult.ACTIVE, ActivityResult.UNKNOWN]
                    )
                    & models.Q(negative_origin="")
                ),
                name="observation_negative_origin_required",
            ),
            # Nothing reports an enzyme turning a compound into itself, and a
            # merge of two duplicate compounds can produce the row by
            # accident, so catch it at the database rather than in the graph.
            models.CheckConstraint(
                condition=models.Q(product__isnull=True)
                | ~models.Q(substrate=models.F("product")),
                name="observation_substrate_is_not_product",
            ),
            # A synthetic row is generated, so it cannot cite a paper.
            models.CheckConstraint(
                condition=~models.Q(source=DataSource.SYNTHETIC)
                | (
                    models.Q(
                        negative_origin__in=[
                            NegativeOrigin.SYNTHETIC_RANDOM,
                            NegativeOrigin.SYNTHETIC_DECOY,
                        ]
                    )
                    & models.Q(paper__isnull=True)
                    & models.Q(extracted_record__isnull=True)
                ),
                name="observation_synthetic_provenance",
            ),
            # A literature row must trace back to a reviewed extraction.
            models.CheckConstraint(
                condition=~models.Q(source=DataSource.LITERATURE)
                | models.Q(extracted_record__isnull=False),
                name="observation_literature_provenance",
            ),
        ]

    def __str__(self):
        return f"{self.enzyme} on {self.substrate}: {self.activity}"
