from django.db import models

from .base import TimeStamped
from .enums import ModelKind


class ModelVersion(TimeStamped):
    """A registered ML artifact, so predictions can cite the exact version."""

    kind = models.CharField(max_length=30, choices=ModelKind.choices)
    name = models.CharField(max_length=200)
    version = models.CharField(max_length=50)
    artifact_path = models.CharField(max_length=500, blank=True)
    parameters = models.JSONField(default=dict)
    trained_at = models.DateTimeField(null=True)
    metrics = models.JSONField(default=dict)
    is_active = models.BooleanField(default=False)
    notes = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["kind", "name", "version"],
                name="uniq_modelversion_kind_name_version",
            )
        ]

    def __str__(self):
        return f"{self.name} {self.version}"
