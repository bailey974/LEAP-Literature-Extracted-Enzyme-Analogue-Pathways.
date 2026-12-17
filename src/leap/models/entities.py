"""Canonical biological entities.

One row per real enzyme or compound. The varied strings that papers use for
them live in a separate mention layer, so these rows hold only stable
identifiers.
"""

from django.db import models

from .base import TimeStamped
from .enums import DataSource


class Organism(TimeStamped):
    name = models.CharField(max_length=300, unique=True)
    ncbi_taxon_id = models.PositiveIntegerField(null=True, unique=True)

    def __str__(self):
        return self.name


class Enzyme(TimeStamped):
    uniprot_accession = models.CharField(
        max_length=20, null=True, blank=True, unique=True
    )
    ec_number = models.CharField(max_length=20, blank=True, db_index=True)
    name = models.CharField(max_length=300)
    organism = models.ForeignKey(
        Organism, null=True, on_delete=models.PROTECT, related_name="enzymes"
    )
    sequence = models.TextField(blank=True)
    sequence_sha256 = models.CharField(max_length=64, blank=True, db_index=True)
    source = models.CharField(max_length=20, choices=DataSource.choices)
    brenda_id = models.CharField(max_length=50, blank=True)

    class Meta:
        constraints = [
            # An enzyme needs an accession, or else a name and an organism.
            # A blank name is "" rather than NULL, so compare against "".
            models.CheckConstraint(
                condition=models.Q(uniprot_accession__isnull=False)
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
