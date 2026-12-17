from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from leap.models import CandidateEvidence, CandidateResult, PredictionStatus

from .factories import (
    make_candidate_evidence,
    make_candidate_result,
    make_compound,
    make_enzyme,
    make_observation,
    make_prediction_request,
)


class PredictionRequestTests(TestCase):
    def test_a_request_may_start_with_only_typed_text(self):
        request = make_prediction_request(
            target_substrate=None,
            target_substrate_text="bisphenol A",
            status=PredictionStatus.RESOLVING,
        )
        request.refresh_from_db()
        self.assertIsNone(request.target_substrate)
        self.assertEqual(request.status, PredictionStatus.RESOLVING)

    def test_a_new_request_defaults_to_resolving_and_top_50(self):
        request = make_prediction_request()
        self.assertEqual(request.status, PredictionStatus.RESOLVING)
        self.assertEqual(request.top_k, 50)
        self.assertEqual(request.graph_config, {})

    def test_succeeding_without_a_resolved_target_is_rejected(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_prediction_request(
                target_substrate=None, status=PredictionStatus.SUCCEEDED
            )

    def test_succeeding_with_a_resolved_target_is_accepted(self):
        request = make_prediction_request(
            target_substrate=make_compound(), status=PredictionStatus.SUCCEEDED
        )
        self.assertEqual(request.status, PredictionStatus.SUCCEEDED)

    def test_failing_without_a_resolved_target_is_accepted(self):
        # Resolution can fail; the request must still be storable as FAILED.
        make_prediction_request(
            target_substrate=None,
            status=PredictionStatus.FAILED,
            error_message="could not resolve",
        )

    def test_a_target_compound_cannot_be_deleted_while_requested(self):
        compound = make_compound()
        make_prediction_request(target_substrate=compound)
        with self.assertRaises(ProtectedError):
            compound.delete()


class CandidateResultTests(TestCase):
    def test_rank_is_unique_within_a_request(self):
        request = make_prediction_request()
        make_candidate_result(request=request, rank=3)
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_candidate_result(request=request, rank=3)

    def test_an_enzyme_appears_once_per_request(self):
        request = make_prediction_request()
        enzyme = make_enzyme()
        make_candidate_result(request=request, rank=1, enzyme=enzyme)
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_candidate_result(request=request, rank=2, enzyme=enzyme)

    def test_the_same_rank_in_another_request_is_allowed(self):
        make_candidate_result(rank=1)
        make_candidate_result(rank=1)
        self.assertEqual(CandidateResult.objects.filter(rank=1).count(), 2)

    def test_the_same_enzyme_in_another_request_is_allowed(self):
        enzyme = make_enzyme()
        make_candidate_result(enzyme=enzyme)
        make_candidate_result(enzyme=enzyme)

    def test_deleting_a_request_deletes_its_results_and_evidence(self):
        evidence = make_candidate_evidence()
        evidence.candidate_result.request.delete()
        self.assertEqual(CandidateResult.objects.count(), 0)
        self.assertEqual(CandidateEvidence.objects.count(), 0)

    def test_a_ranked_enzyme_cannot_be_deleted(self):
        result = make_candidate_result()
        with self.assertRaises(ProtectedError):
            result.enzyme.delete()

    def test_score_components_are_kept_separately(self):
        parts = {"graph": 0.4, "protein_similarity": 0.3, "reranker": 0.1}
        result = make_candidate_result(score=0.8, score_components=parts)
        result.refresh_from_db()
        self.assertEqual(result.score_components, parts)


class CandidateEvidenceTests(TestCase):
    def test_evidence_links_a_result_to_its_observation(self):
        observation = make_observation()
        evidence = make_candidate_evidence(
            observation=observation, relation="direct", weight=None
        )
        evidence.refresh_from_db()
        self.assertEqual(evidence.observation, observation)
        self.assertIsNone(evidence.weight)

    def test_an_observation_cited_as_evidence_cannot_be_deleted(self):
        evidence = make_candidate_evidence()
        with self.assertRaises(ProtectedError):
            evidence.observation.delete()
