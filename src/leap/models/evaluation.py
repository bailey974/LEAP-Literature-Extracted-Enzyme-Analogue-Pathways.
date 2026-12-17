"""Frozen datasets and the evaluation runs that use them.

LEAP asks whether real negatives mined from papers train a better model than
synthetic ones. That comparison only means something if a run can say exactly
which observations it saw, and the validated data keeps changing underneath
(approvals, re-reviews, regenerated synthetic negatives). A `DatasetSnapshot`
freezes a set of observations and their splits so an old run can be
reproduced or re-split.

Synthetic negatives are generated once per snapshot and reused, so the
synthetic and combined arms differ only in the variable under test.
"""

from django.conf import settings
from django.db import models

from .base import TimeStamped
from .enums import NegativesUsed, SplitKind
from .observations import Observation
from .representations import ModelVersion


class DatasetSnapshot(TimeStamped):
    """A frozen set of observations and the split each one fell in.

    **A snapshot is filtered when it is built, and consumers must not filter
    it again on `is_current`.** Membership protects a row from deletion but
    not from change: promoting a rerun flips `is_current` on a row an old
    snapshot already cites. Re-applying `.current()` inside a snapshot would
    therefore shrink an old run's dataset every time someone re-reviewed a
    paper, making the run irreproducible -- the one thing snapshots exist to
    prevent. So whoever creates the snapshot applies `.current()` and whatever
    else the experiment wants; after that, membership *is* the filter. The
    graph projection is a different case: it projects the live dataset rather
    than a snapshot, so it does filter on `is_current` (spec 8.1).
    """

    name = models.CharField(max_length=200, unique=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT
    )
    description = models.TextField(blank=True)
    observations = models.ManyToManyField(Observation, through="SnapshotMembership")

    def __str__(self):
        return self.name


class SnapshotMembership(TimeStamped):
    snapshot = models.ForeignKey(DatasetSnapshot, on_delete=models.CASCADE)
    # PROTECT: a snapshot makes its observations undeletable, so a row that a
    # run's numbers depend on stays citable.
    observation = models.ForeignKey(Observation, on_delete=models.PROTECT)
    split = models.CharField(max_length=20, choices=SplitKind.choices)

    class Meta:
        constraints = [
            # One row cannot sit in two splits of the same snapshot. Other
            # snapshots may still contain it.
            models.UniqueConstraint(
                fields=["snapshot", "observation"],
                name="unique_observation_per_snapshot",
            ),
        ]

    def __str__(self):
        return f"{self.snapshot} / {self.observation_id} ({self.split})"


class EvaluationRun(TimeStamped):
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    snapshot = models.ForeignKey(DatasetSnapshot, on_delete=models.PROTECT)
    # A column rather than a key in `parameters`: the whole comparison turns
    # on it and the dashboard groups by it.
    negatives_used = models.CharField(max_length=20, choices=NegativesUsed.choices)
    model_version = models.ForeignKey(
        ModelVersion, null=True, blank=True, on_delete=models.PROTECT
    )
    split_strategy = models.CharField(max_length=100, blank=True)
    parameters = models.JSONField(default=dict)
    metrics = models.JSONField(default=dict)
    observation_count = models.PositiveIntegerField(default=0)

    def __str__(self):
        return self.name
