from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from leap.models import Compound, DataSource, EntityMerge, EntityType, Enzyme

from .factories import make_compound, make_enzyme, make_organism


class OrganismTests(TestCase):
    def test_duplicate_name_is_rejected(self):
        make_organism(name="Trametes versicolor")
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_organism(name="Trametes versicolor")

    def test_two_organisms_without_a_taxon_id_are_allowed(self):
        make_organism(ncbi_taxon_id=None)
        make_organism(ncbi_taxon_id=None)

    def test_organism_with_enzymes_cannot_be_deleted(self):
        organism = make_organism()
        make_enzyme(organism=organism)
        with self.assertRaises(ProtectedError):
            organism.delete()


class EnzymeConstraintTests(TestCase):
    def test_accession_alone_is_enough(self):
        Enzyme.objects.create(
            uniprot_accession="P12345", source=DataSource.UNIPROT
        )

    def test_name_and_organism_alone_is_enough(self):
        Enzyme.objects.create(
            name="laccase", organism=make_organism(), source=DataSource.LITERATURE
        )

    def test_name_without_accession_or_organism_is_rejected(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Enzyme.objects.create(name="laccase", source=DataSource.LITERATURE)

    def test_organism_without_accession_or_name_is_rejected(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Enzyme.objects.create(
                organism=make_organism(), source=DataSource.LITERATURE
            )

    def test_duplicate_accession_is_rejected(self):
        make_enzyme(uniprot_accession="P12345")
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_enzyme(uniprot_accession="P12345")

    def test_factory_defaults_do_not_collide(self):
        make_enzyme()
        make_enzyme()
        self.assertEqual(Enzyme.objects.count(), 2)


    def test_an_empty_accession_does_not_count_as_identifiable(self):
        # "" is not NULL, so without the extra clause a blank accession would
        # satisfy the constraint and leave an enzyme nothing can identify.
        with self.assertRaises(IntegrityError), transaction.atomic():
            Enzyme.objects.create(
                uniprot_accession="", name="", source=DataSource.LITERATURE
            )


class EntityMergeConstraintTests(TestCase):
    def test_a_merge_needs_exactly_one_target(self):
        for targets in (
            {},
            {
                "merged_into_enzyme": make_enzyme(),
                "merged_into_compound": make_compound(),
            },
        ):
            with self.subTest(targets=sorted(targets)):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    EntityMerge.objects.create(
                        entity_type=EntityType.ENZYME,
                        merged_from_id=1,
                        merged_from_repr="gone",
                        **targets,
                    )


class CompoundTests(TestCase):
    def test_compound_without_a_structure_is_allowed(self):
        # a name-only compound must still be storable (spec 7.4)
        Compound.objects.create(
            name="unidentified metabolite", source=DataSource.LITERATURE
        )

    def test_two_compounds_without_an_inchikey_are_allowed(self):
        make_compound(inchikey=None)
        make_compound(inchikey=None)
        self.assertEqual(Compound.objects.count(), 2)

    def test_duplicate_inchikey_is_rejected(self):
        make_compound(inchikey="A" * 14 + "-UHFFFAOYSA-N")
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_compound(inchikey="A" * 14 + "-UHFFFAOYSA-N")

    def test_pollutant_flag_defaults_to_false(self):
        self.assertFalse(make_compound().is_pollutant_of_interest)
