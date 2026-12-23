from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from leap.models import (
    ActivityResult,
    DataImport,
    DataSource,
    NegativeOrigin,
    NegativesUsed,
    Observation,
)

from .factories import (
    make_compound,
    make_data_import,
    make_enzyme,
    make_extracted_record,
    make_observation,
    make_paper,
)


class ObservationConstraintTests(TestCase):
    def assertRejected(self, **fields):
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_observation(**fields)

    def test_weak_without_negative_origin_is_rejected(self):
        self.assertRejected(activity=ActivityResult.WEAK, negative_origin="")

    def test_inactive_without_negative_origin_is_rejected(self):
        self.assertRejected(activity=ActivityResult.INACTIVE, negative_origin="")

    def test_active_with_a_negative_origin_is_rejected(self):
        self.assertRejected(
            activity=ActivityResult.ACTIVE,
            negative_origin=NegativeOrigin.REPORTED_INACTIVE,
        )

    def test_unknown_with_a_negative_origin_is_rejected(self):
        self.assertRejected(
            activity=ActivityResult.UNKNOWN,
            negative_origin=NegativeOrigin.REPORTED_INACTIVE,
        )

    def test_valid_activity_and_origin_pairs_are_accepted(self):
        make_observation(activity=ActivityResult.ACTIVE)
        make_observation(activity=ActivityResult.UNKNOWN)
        make_observation(activity=ActivityResult.INACTIVE)
        make_observation(activity=ActivityResult.WEAK)
        self.assertEqual(Observation.objects.count(), 4)

    def test_synthetic_may_not_cite_a_paper(self):
        self.assertRejected(
            source=DataSource.SYNTHETIC,
            negative_origin=NegativeOrigin.SYNTHETIC_RANDOM,
            activity=ActivityResult.INACTIVE,
            paper=make_paper(),
        )

    def test_synthetic_may_not_cite_an_extracted_record(self):
        self.assertRejected(
            source=DataSource.SYNTHETIC,
            extracted_record=make_extracted_record(),
        )

    def test_synthetic_needs_a_synthetic_origin(self):
        self.assertRejected(
            source=DataSource.SYNTHETIC,
            negative_origin=NegativeOrigin.REPORTED_INACTIVE,
        )

    def test_synthetic_with_both_synthetic_origins_is_accepted(self):
        make_observation(source=DataSource.SYNTHETIC)
        make_observation(
            source=DataSource.SYNTHETIC, negative_origin=NegativeOrigin.SYNTHETIC_DECOY
        )
        self.assertEqual(Observation.objects.count(), 2)

    def test_literature_requires_an_extracted_record(self):
        self.assertRejected(source=DataSource.LITERATURE, extracted_record=None)

    def test_curated_import_row_needs_no_extracted_record(self):
        row = make_observation(
            source=DataSource.BRENDA, data_import=make_data_import()
        )
        self.assertIsNone(row.extracted_record)

    def test_same_pair_may_be_observed_twice(self):
        # two papers reporting one pair is evidence, not a duplicate
        enzyme = make_enzyme()
        first = make_observation(enzyme=enzyme)
        make_observation(enzyme=enzyme, substrate=first.substrate)
        self.assertEqual(Observation.objects.count(), 2)

    def test_extracted_record_backs_at_most_one_observation(self):
        record = make_extracted_record()
        make_observation(extracted_record=record)
        self.assertRejected(extracted_record=record)

    def test_enzyme_with_observations_cannot_be_deleted(self):
        row = make_observation()
        with self.assertRaises(ProtectedError):
            row.enzyme.delete()

    def test_a_compound_cannot_be_both_substrate_and_product(self):
        # Nothing reports an enzyme turning a compound into itself, and a
        # merge of two duplicate compounds can produce the row by accident.
        compound = make_compound()
        self.assertRejected(substrate=compound, product=compound)

    def test_a_product_may_still_be_absent(self):
        self.assertIsNone(make_observation(product=None).product)


class DataImportTests(TestCase):
    def test_uploaded_files_land_in_their_own_directory(self):
        # Without upload_to, an import dump lands loose in MEDIA_ROOT next to
        # the papers.
        field = DataImport._meta.get_field("source_file")
        self.assertEqual(field.upload_to, "imports/")


class LabelSetTests(TestCase):
    def setUp(self):
        self.active = make_observation(activity=ActivityResult.ACTIVE)
        self.inactive = make_observation(activity=ActivityResult.INACTIVE)
        self.weak = make_observation(activity=ActivityResult.WEAK)
        self.unknown = make_observation(activity=ActivityResult.UNKNOWN)
        self.synthetic = make_observation(source=DataSource.SYNTHETIC)

    def pks(self, queryset):
        return set(queryset.values_list("pk", flat=True))

    def test_real_negatives_excludes_weak(self):
        self.assertNotIn(self.weak.pk, self.pks(Observation.objects.real_negatives()))
        self.assertEqual(Observation.objects.real_negatives().count(), 1)

    def test_real_negatives_excludes_synthetic(self):
        self.assertEqual(
            self.pks(Observation.objects.real_negatives()), {self.inactive.pk}
        )

    def test_synthetic_negatives_are_synthetic_source_only(self):
        self.assertEqual(
            self.pks(Observation.objects.synthetic_negatives()), {self.synthetic.pk}
        )

    def test_positives_are_active_rows(self):
        self.assertEqual(self.pks(Observation.objects.positives()), {self.active.pk})

    def test_weak_returns_weak_rows(self):
        self.assertEqual(self.pks(Observation.objects.weak()), {self.weak.pk})

    def test_current_excludes_superseded_rows(self):
        self.inactive.is_current = False
        self.inactive.save()
        self.assertNotIn(self.inactive.pk, self.pks(Observation.objects.current()))
        self.assertEqual(Observation.objects.current().count(), 4)

    def test_label_sets_can_be_chained_with_current(self):
        self.inactive.is_current = False
        self.inactive.save()
        self.assertEqual(Observation.objects.current().real_negatives().count(), 0)

    def test_for_negatives_used_synthetic_only(self):
        self.assertEqual(
            self.pks(Observation.objects.for_negatives_used(NegativesUsed.SYNTHETIC_ONLY)),
            {self.synthetic.pk},
        )

    def test_for_negatives_used_real_only(self):
        self.assertEqual(
            self.pks(Observation.objects.for_negatives_used(NegativesUsed.REAL_ONLY)),
            {self.inactive.pk},
        )

    def test_for_negatives_used_combined_includes_both_sets(self):
        self.assertEqual(
            self.pks(Observation.objects.for_negatives_used(NegativesUsed.COMBINED)),
            {self.inactive.pk, self.synthetic.pk},
        )

    def test_a_weak_synthetic_row_is_not_a_negative_in_any_arm(self):
        # Weak rows are kept out of the real arm so the arms stay comparable,
        # so the synthetic side has to keep them out as well.
        weak_synthetic = make_observation(
            source=DataSource.SYNTHETIC, activity=ActivityResult.WEAK
        )
        for arm in (NegativesUsed.SYNTHETIC_ONLY, NegativesUsed.COMBINED):
            self.assertNotIn(
                weak_synthetic.pk,
                self.pks(Observation.objects.for_negatives_used(arm)),
            )

    def test_for_negatives_used_none_is_empty(self):
        self.assertEqual(
            Observation.objects.for_negatives_used(NegativesUsed.NONE).count(), 0
        )

    def test_for_negatives_used_refuses_an_unrecognised_value(self):
        # An empty negative set in the one arm the project turns on would read
        # as "real negatives did not help", not as a typo.
        with self.assertRaisesMessage(ValueError, "real-only"):
            Observation.objects.for_negatives_used("real-only")


class CheckDuplicateObservationsCommandTests(TestCase):
    """Double-counting the match key cannot see, because it keys on text."""

    def test_command_reports_a_pair_counted_twice_in_one_paper(self):
        paper = make_paper()
        enzyme = make_enzyme()
        substrate = make_compound()
        for _ in range(2):
            make_observation(
                enzyme=enzyme,
                substrate=substrate,
                extracted_record=make_extracted_record(paper=paper),
            )

        out = StringIO()
        with self.assertRaises(CommandError):
            call_command("check_duplicate_observations", stdout=out)

        self.assertIn(
            f"paper {paper.id} enzyme {enzyme.id} substrate {substrate.id}",
            out.getvalue(),
        )
        self.assertIn("2 current observations", out.getvalue())

    def test_command_ignores_a_superseded_duplicate(self):
        paper = make_paper()
        enzyme = make_enzyme()
        substrate = make_compound()
        make_observation(
            enzyme=enzyme,
            substrate=substrate,
            extracted_record=make_extracted_record(paper=paper),
        )
        make_observation(
            enzyme=enzyme,
            substrate=substrate,
            is_current=False,
            extracted_record=make_extracted_record(paper=paper),
        )

        out = StringIO()
        call_command("check_duplicate_observations", stdout=out)

        self.assertIn("No duplicated current observations.", out.getvalue())

    def test_command_ignores_paperless_rows(self):
        # Imported and synthetic rows have no paper. Grouping them together
        # would make the command fail on any dataset holding more than one
        # synthetic negative, which is every dataset it will ever run on.
        enzyme = make_enzyme()
        substrate = make_compound()
        for _ in range(2):
            make_observation(
                enzyme=enzyme, substrate=substrate, source=DataSource.SYNTHETIC
            )

        out = StringIO()
        call_command("check_duplicate_observations", stdout=out)

        self.assertIn("No duplicated current observations.", out.getvalue())

    def test_command_passes_when_two_papers_report_one_pair(self):
        # Two papers reporting one pair is evidence, not double-counting.
        enzyme = make_enzyme()
        substrate = make_compound()
        make_observation(enzyme=enzyme, substrate=substrate)
        make_observation(enzyme=enzyme, substrate=substrate)

        out = StringIO()
        call_command("check_duplicate_observations", stdout=out)

        self.assertIn("No duplicated current observations.", out.getvalue())
