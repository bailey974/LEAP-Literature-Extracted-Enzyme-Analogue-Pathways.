from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from leap.models import (
    ActivityResult,
    DatasetSnapshot,
    DataSource,
    GraphSyncLog,
    GraphSyncMode,
    JobStatus,
    NegativeOrigin,
    NegativesUsed,
    Observation,
    SnapshotMembership,
    SplitKind,
)

from .factories import (
    make_data_import,
    make_evaluation_run,
    make_observation,
    make_snapshot,
    make_snapshot_membership,
)


class DatasetSnapshotTests(TestCase):
    def test_an_observation_cannot_be_in_two_splits_of_one_snapshot(self):
        snapshot = make_snapshot()
        observation = make_observation()
        make_snapshot_membership(
            snapshot=snapshot, observation=observation, split=SplitKind.TRAIN
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_snapshot_membership(
                snapshot=snapshot, observation=observation, split=SplitKind.TEST
            )

    def test_an_observation_may_appear_in_two_snapshots(self):
        observation = make_observation()
        first = make_snapshot()
        second = make_snapshot()
        make_snapshot_membership(snapshot=first, observation=observation)
        make_snapshot_membership(
            snapshot=second, observation=observation, split=SplitKind.TEST
        )
        self.assertEqual(first.observations.get(), observation)
        self.assertEqual(second.observations.get(), observation)

    def test_a_snapshot_protects_its_observations_from_deletion(self):
        # The point of a snapshot: a cited row stays citable, so a run's
        # numbers stay reproducible.
        observation = make_observation()
        make_snapshot_membership(observation=observation)
        with self.assertRaises(ProtectedError):
            observation.delete()
        self.assertTrue(Observation.objects.filter(pk=observation.pk).exists())

    def test_deleting_a_snapshot_removes_its_memberships_only(self):
        membership = make_snapshot_membership()
        observation = membership.observation
        snapshot = membership.snapshot
        snapshot.delete()
        self.assertFalse(DatasetSnapshot.objects.filter(pk=snapshot.pk).exists())
        self.assertFalse(
            SnapshotMembership.objects.filter(pk=membership.pk).exists()
        )
        self.assertTrue(Observation.objects.filter(pk=observation.pk).exists())

    def test_a_snapshot_name_is_unique(self):
        make_snapshot(name="2026-12 freeze")
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_snapshot(name="2026-12 freeze")


class EvaluationRunTests(TestCase):
    def test_runs_over_one_snapshot_differ_only_by_negatives_used(self):
        snapshot = make_snapshot()
        synthetic = make_evaluation_run(
            snapshot=snapshot, negatives_used=NegativesUsed.SYNTHETIC_ONLY
        )
        real = make_evaluation_run(
            snapshot=snapshot, negatives_used=NegativesUsed.REAL_ONLY
        )
        self.assertEqual(synthetic.snapshot, real.snapshot)
        self.assertEqual(snapshot.evaluationrun_set.count(), 2)
        self.assertEqual(
            list(
                snapshot.evaluationrun_set.filter(
                    negatives_used=NegativesUsed.REAL_ONLY
                )
            ),
            [real],
        )

    def test_a_run_requires_a_snapshot(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_evaluation_run(snapshot=None)

    def test_a_snapshot_with_runs_cannot_be_deleted(self):
        run = make_evaluation_run()
        with self.assertRaises(ProtectedError):
            run.snapshot.delete()

    def test_a_run_names_the_negatives_it_saw(self):
        # The one query the research question is reproduced from: a run's
        # snapshot, narrowed to the negative set the run says it used.
        snapshot = make_snapshot()
        real = make_observation(activity=ActivityResult.INACTIVE)
        synthetic = make_observation(source=DataSource.SYNTHETIC)
        for observation in (real, synthetic, make_observation()):
            make_snapshot_membership(snapshot=snapshot, observation=observation)
        run = make_evaluation_run(
            snapshot=snapshot, negatives_used=NegativesUsed.REAL_ONLY
        )

        negatives = run.snapshot.observations.for_negatives_used(run.negatives_used)

        self.assertEqual(list(negatives), [real])

    def test_metrics_and_parameters_default_to_empty(self):
        run = make_evaluation_run()
        run.refresh_from_db()
        self.assertEqual(run.metrics, {})
        self.assertEqual(run.parameters, {})
        self.assertEqual(run.observation_count, 0)


class GraphSyncLogTests(TestCase):
    def test_a_log_row_can_be_stored_with_counts_defaulting_to_zero(self):
        log = GraphSyncLog.objects.create(mode=GraphSyncMode.FULL)
        log.refresh_from_db()
        self.assertEqual(log.status, JobStatus.PENDING)
        self.assertEqual((log.nodes_written, log.relationships_written), (0, 0))
        self.assertIsNone(log.started_at)


class CuratedNegativeTests(TestCase):
    def test_a_curated_brenda_negative_counts_as_a_real_negative(self):
        obs = make_observation(
            source=DataSource.BRENDA,
            activity=ActivityResult.INACTIVE,
            negative_origin=NegativeOrigin.CURATED_NEGATIVE,
            data_import=make_data_import(),
        )
        obs.refresh_from_db()
        self.assertEqual(obs.negative_origin, NegativeOrigin.CURATED_NEGATIVE)
        self.assertIn(obs, Observation.objects.real_negatives())
