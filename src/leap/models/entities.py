"""Canonical biological entities.

One row per real enzyme or compound. The varied strings that papers use for
them live in a separate mention layer, so these rows hold only stable
identifiers.
"""

from django.conf import settings
from django.db import models

from .base import TimeStamped, normalise_text
from .enums import DataSource, EntityType, ResolutionMethod
from .extraction import ExtractedRecord
from .papers import Paper


class Organism(TimeStamped):
    name = models.CharField(max_length=300, unique=True)
    ncbi_taxon_id = models.PositiveIntegerField(null=True, blank=True, unique=True)

    def __str__(self):
        return self.name


class Enzyme(TimeStamped):
    uniprot_accession = models.CharField(
        max_length=20, null=True, blank=True, unique=True
    )
    ec_number = models.CharField(max_length=20, blank=True, db_index=True)
    name = models.CharField(max_length=300)
    organism = models.ForeignKey(
        Organism,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="enzymes",
    )
    sequence = models.TextField(blank=True)
    sequence_sha256 = models.CharField(max_length=64, blank=True, db_index=True)
    source = models.CharField(max_length=20, choices=DataSource.choices)
    brenda_id = models.CharField(max_length=50, blank=True)

    class Meta:
        constraints = [
            # An enzyme needs an accession, or else a name and an organism.
            # A blank accession or name is "" rather than NULL, so each is
            # compared against "" as well: an empty-string accession
            # identifies nothing.
            models.CheckConstraint(
                condition=(
                    models.Q(uniprot_accession__isnull=False)
                    & ~models.Q(uniprot_accession="")
                )
                | (~models.Q(name="") & models.Q(organism__isnull=False)),
                name="enzyme_identifiable",
            )
        ]

    def __str__(self):
        return self.uniprot_accession or self.name


class Compound(TimeStamped):
    # inchikey and canonical_smiles stay empty when the structure could not be
    # parsed; the compound is kept by name and left out of similarity search.
    inchikey = models.CharField(max_length=27, null=True, blank=True, unique=True)
    canonical_smiles = models.TextField(blank=True)
    name = models.CharField(max_length=300)
    chebi_id = models.CharField(max_length=50, blank=True)
    pubchem_cid = models.CharField(max_length=50, blank=True)
    is_pollutant_of_interest = models.BooleanField(default=False)
    source = models.CharField(max_length=20, choices=DataSource.choices)

    def __str__(self):
        return self.name


class Mention(TimeStamped):
    """The exact string one paper used for an enzyme or compound.

    The text is kept as written so the mention can be resolved again when
    better identifiers turn up. Until then `resolved_to` stays empty, and an
    unresolved mention does not stop a reviewer approving a record. Each
    concrete subclass adds its own `resolved_to`, since the two point at
    different models.
    """

    surface_text = models.CharField(max_length=300)
    # Filled in by save(); bulk_create and update() skip it.
    normalised_text = models.CharField(max_length=300, db_index=True)
    paper = models.ForeignKey(
        Paper, on_delete=models.CASCADE, related_name="%(class)ss"
    )
    extracted_record = models.ForeignKey(
        ExtractedRecord,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="%(class)ss",
    )
    resolution_method = models.CharField(
        max_length=20, choices=ResolutionMethod.choices, blank=True
    )
    resolution_confidence = models.FloatField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        abstract = True

    @staticmethod
    def normalise(text: str) -> str:
        return normalise_text(text)

    @property
    def is_resolved(self) -> bool:
        # Read the id, not the object, so this never queries the database.
        return self.resolved_to_id is not None

    def save(self, *args, **kwargs):
        self.normalised_text = self.normalise(self.surface_text)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.surface_text


class EnzymeMention(Mention):
    resolved_to = models.ForeignKey(
        Enzyme, null=True, blank=True, on_delete=models.PROTECT, related_name="mentions"
    )


class CompoundMention(Mention):
    resolved_to = models.ForeignKey(
        Compound,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="mentions",
    )


class EntityMerge(TimeStamped):
    """Audit record of a duplicate enzyme or compound folded into another.

    The duplicate row is deleted, so what it was is kept as text. Exactly one
    of the two `merged_into_*` fields is set, matching `entity_type`.
    """

    entity_type = models.CharField(max_length=20, choices=EntityType.choices)
    merged_from_id = models.BigIntegerField()
    merged_from_repr = models.TextField()
    merged_into_enzyme = models.ForeignKey(
        Enzyme, null=True, blank=True, on_delete=models.CASCADE, related_name="merges"
    )
    merged_into_compound = models.ForeignKey(
        Compound, null=True, blank=True, on_delete=models.CASCADE, related_name="merges"
    )
    merged_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    reason = models.TextField(blank=True)

    class Meta:
        constraints = [
            # An audit row that names no survivor, or two, says nothing about
            # where the deleted entity went.
            models.CheckConstraint(
                condition=models.Q(
                    merged_into_enzyme__isnull=False,
                    merged_into_compound__isnull=True,
                )
                | models.Q(
                    merged_into_enzyme__isnull=True,
                    merged_into_compound__isnull=False,
                ),
                name="entity_merge_has_one_target",
            )
        ]

    def __str__(self):
        return f"{self.entity_type} {self.merged_from_id} merged away"
