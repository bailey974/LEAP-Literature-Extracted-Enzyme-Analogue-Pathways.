from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from leap.models import (
    ActivityResult,
    DataSource,
    NegativeOrigin,
    NegativesUsed,
    Observation,
)

from .factories import (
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

    def test_for_negatives_used_none_is_empty(self):
        self.assertEqual(
            Observation.objects.for_negatives_used(NegativesUsed.NONE).count(), 0
        )
