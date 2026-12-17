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
    trained_at = models.DateTimeField(null=True, blank=True)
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


class ProteinEmbedding(TimeStamped):
    """Where the embedding of one enzyme, by one model version, is stored.

    The vector itself lives in the file store, not in the database: a
    1280-float ESM-2 vector per enzyme has no place in a column.
    """

    # Embeddings are recomputable, so they go with the enzyme. A model version
    # that embeddings cite cannot be deleted from under them.
    enzyme = models.ForeignKey(
        "Enzyme", on_delete=models.CASCADE, related_name="embeddings"
    )
    model_version = models.ForeignKey(
        ModelVersion, on_delete=models.PROTECT, related_name="embeddings"
    )
    dim = models.PositiveIntegerField()
    vector_path = models.CharField(max_length=500)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["enzyme", "model_version"],
                name="uniq_proteinembedding_enzyme_model_version",
            )
        ]

    def __str__(self):
        return f"{self.enzyme} by {self.model_version}"


class CompoundFingerprint(TimeStamped):
    """A compound's RDKit fingerprint of one type, kept as packed bits."""

    compound = models.ForeignKey(
        "Compound", on_delete=models.CASCADE, related_name="fingerprints"
    )
    fingerprint_type = models.CharField(max_length=50)
    bits = models.BinaryField()
    rdkit_version = models.CharField(max_length=50, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["compound", "fingerprint_type"],
                name="uniq_compoundfingerprint_compound_type",
            )
        ]

    def __str__(self):
        return f"{self.fingerprint_type} of {self.compound}"
