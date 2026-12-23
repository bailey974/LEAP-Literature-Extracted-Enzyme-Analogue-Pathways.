"""Merging a duplicate canonical entity into the one that survives."""

from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from leap.models import (
    CandidateResult,
    Compound,
    CompoundFingerprint,
    CompoundMention,
    Enzyme,
    EnzymeMention,
    EntityMerge,
    Observation,
    ProteinEmbedding,
    ReviewState,
)
from leap.services.merge import merge_compounds, merge_enzymes

from .factories import (
    make_candidate_result,
    make_compound,
    make_compound_fingerprint,
    make_compound_mention,
    make_enzyme,
    make_enzyme_mention,
    make_extracted_record,
    make_model_version,
    make_observation,
    make_prediction_request,
    make_protein_embedding,
    make_user,
)


class MergeEnzymeTests(TestCase):
    def setUp(self):
        self.duplicate = make_enzyme()
        self.survivor = make_enzyme()

    def test_merge_repoints_observations_and_deletes_the_duplicate(self):
        observation = make_observation(enzyme=self.duplicate)
        duplicate_id = self.duplicate.id

        merge = merge_enzymes(self.duplicate, self.survivor)

        observation.refresh_from_db()
        self.assertEqual(observation.enzyme, self.survivor)
        self.assertFalse(Enzyme.objects.filter(id=duplicate_id).exists())
        self.assertEqual(merge.merged_into_enzyme, self.survivor)
        self.assertEqual(merge.entity_type, "enzyme")
        self.assertIsNone(merge.merged_into_compound)

    def test_merge_repoints_non_current_observations(self):
        old = make_observation(enzyme=self.duplicate, is_current=False)

        merge_enzymes(self.duplicate, self.survivor)

        old.refresh_from_db()
        self.assertEqual(old.enzyme, self.survivor)
        self.assertFalse(old.is_current)

    def test_merge_repoints_mentions_on_pending_and_rejected_records(self):
        pending = make_enzyme_mention(
            resolved_to=self.duplicate,
            extracted_record=make_extracted_record(review_state=ReviewState.PENDING),
        )
        rejected = make_enzyme_mention(
            resolved_to=self.duplicate,
            extracted_record=make_extracted_record(review_state=ReviewState.REJECTED),
        )
        orphan = make_enzyme_mention(resolved_to=self.duplicate)

        merge_enzymes(self.duplicate, self.survivor)

        for mention in (pending, rejected, orphan):
            mention.refresh_from_db()
            self.assertEqual(mention.resolved_to, self.survivor)

    def test_merge_leaves_unrelated_rows_alone(self):
        other = make_enzyme()
        other_mention = make_enzyme_mention(resolved_to=other)
        other_observation = make_observation(enzyme=other)

        merge_enzymes(self.duplicate, self.survivor)

        other_mention.refresh_from_db()
        other_observation.refresh_from_db()
        self.assertEqual(other_mention.resolved_to, other)
        self.assertEqual(other_observation.enzyme, other)

    def test_merge_repoints_embeddings(self):
        embedding = make_protein_embedding(enzyme=self.duplicate)

        merge_enzymes(self.duplicate, self.survivor)

        embedding.refresh_from_db()
        self.assertEqual(embedding.enzyme, self.survivor)

    def test_merge_refuses_when_both_have_an_embedding_for_one_model_version(self):
        version = make_model_version()
        make_protein_embedding(enzyme=self.duplicate, model_version=version)
        make_protein_embedding(enzyme=self.survivor, model_version=version)
        observation = make_observation(enzyme=self.duplicate)

        with self.assertRaisesMessage(ValueError, "embedding"):
            merge_enzymes(self.duplicate, self.survivor)

        # Nothing moved and nothing was deleted.
        observation.refresh_from_db()
        self.assertEqual(observation.enzyme, self.duplicate)
        self.assertTrue(Enzyme.objects.filter(id=self.duplicate.id).exists())
        self.assertEqual(ProteinEmbedding.objects.count(), 2)
        self.assertEqual(EntityMerge.objects.count(), 0)

    def test_merge_allows_embeddings_from_different_model_versions(self):
        make_protein_embedding(enzyme=self.duplicate)
        make_protein_embedding(enzyme=self.survivor)

        merge_enzymes(self.duplicate, self.survivor)

        self.assertEqual(self.survivor.embeddings.count(), 2)

    def test_merge_records_a_snapshot_of_the_deleted_row(self):
        duplicate_id = self.duplicate.id
        user = make_user()

        merge = merge_enzymes(
            self.duplicate, self.survivor, merged_by=user, reason="same protein"
        )

        self.assertIn(self.duplicate.name, merge.merged_from_repr)
        self.assertIn(self.duplicate.uniprot_accession, merge.merged_from_repr)
        self.assertEqual(merge.merged_from_id, duplicate_id)
        self.assertEqual(merge.merged_by, user)
        self.assertEqual(merge.reason, "same protein")
        self.assertEqual(EntityMerge.objects.get(), merge)

    def test_merging_an_entity_into_itself_raises(self):
        observation = make_observation(enzyme=self.survivor)

        with self.assertRaises(ValueError):
            merge_enzymes(self.survivor, self.survivor)

        observation.refresh_from_db()
        self.assertEqual(observation.enzyme, self.survivor)
        self.assertEqual(EntityMerge.objects.count(), 0)

    def test_a_failure_part_way_leaves_nothing_changed(self):
        observation = make_observation(enzyme=self.duplicate)

        with mock.patch.object(EntityMerge, "save", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                merge_enzymes(self.duplicate, self.survivor)

        observation.refresh_from_db()
        self.assertEqual(observation.enzyme, self.duplicate)
        self.assertTrue(Enzyme.objects.filter(id=self.duplicate.id).exists())

    def test_chained_merge_keeps_the_earlier_audit_row(self):
        third = make_enzyme()
        first = merge_enzymes(self.duplicate, self.survivor)
        first_repr = first.merged_from_repr

        merge_enzymes(self.survivor, third)

        first.refresh_from_db()
        self.assertEqual(first.merged_into_enzyme, third)
        self.assertEqual(first.merged_from_repr, first_repr)
        self.assertEqual(EntityMerge.objects.count(), 2)

    def test_merge_repoints_ranked_results(self):
        # An enzyme that has appeared in a ranked list is PROTECTed by it, so
        # without this the most interesting enzymes are the unmergeable ones.
        result = make_candidate_result(enzyme=self.duplicate)
        duplicate_id = self.duplicate.id

        merge_enzymes(self.duplicate, self.survivor)

        result.refresh_from_db()
        self.assertEqual(result.enzyme, self.survivor)
        self.assertFalse(Enzyme.objects.filter(id=duplicate_id).exists())

    def test_merge_refuses_when_both_were_ranked_in_one_request(self):
        # The likely shape for a true duplicate: one request ranked both, and
        # (request, enzyme) is unique, so repointing would collide. Dropping a
        # row silently would change a published ranking without saying so.
        request = make_prediction_request()
        make_candidate_result(request=request, enzyme=self.duplicate, rank=1)
        make_candidate_result(request=request, enzyme=self.survivor, rank=2)

        with self.assertRaisesMessage(ValueError, str(request.id)):
            merge_enzymes(self.duplicate, self.survivor)

        self.assertTrue(Enzyme.objects.filter(id=self.duplicate.id).exists())
        self.assertEqual(CandidateResult.objects.count(), 2)
        self.assertEqual(EntityMerge.objects.count(), 0)

    def test_merge_allows_ranked_results_in_different_requests(self):
        make_candidate_result(enzyme=self.duplicate)
        make_candidate_result(enzyme=self.survivor)

        merge_enzymes(self.duplicate, self.survivor)

        self.assertEqual(
            CandidateResult.objects.filter(enzyme=self.survivor).count(), 2
        )


class MergeCompoundTests(TestCase):
    def setUp(self):
        self.duplicate = make_compound()
        self.survivor = make_compound()

    def test_merge_repoints_both_substrate_and_product_references(self):
        as_substrate = make_observation(substrate=self.duplicate)
        as_product = make_observation(product=self.duplicate)
        old = make_observation(substrate=self.duplicate, is_current=False)
        old_product = make_observation(product=self.duplicate, is_current=False)
        duplicate_id = self.duplicate.id

        merge = merge_compounds(self.duplicate, self.survivor)

        as_substrate.refresh_from_db()
        as_product.refresh_from_db()
        old.refresh_from_db()
        old_product.refresh_from_db()
        self.assertEqual(as_substrate.substrate, self.survivor)
        self.assertEqual(as_product.product, self.survivor)
        self.assertEqual(old.substrate, self.survivor)
        self.assertEqual(old_product.product, self.survivor)
        self.assertFalse(Compound.objects.filter(id=duplicate_id).exists())
        self.assertEqual(merge.entity_type, "compound")
        self.assertEqual(merge.merged_into_compound, self.survivor)
        self.assertIsNone(merge.merged_into_enzyme)

    def test_merge_refuses_when_it_would_make_a_compound_its_own_product(self):
        # Substrate A with product B, where B turns out to be A: the merged
        # row would break observation_substrate_is_not_product.
        make_observation(substrate=self.survivor, product=self.duplicate)
        with self.assertRaises(ValueError):
            merge_compounds(self.duplicate, self.survivor)
        self.assertTrue(Compound.objects.filter(id=self.duplicate.id).exists())

    def test_merge_refuses_the_same_clash_the_other_way_round(self):
        make_observation(substrate=self.duplicate, product=self.survivor)
        with self.assertRaises(ValueError):
            merge_compounds(self.duplicate, self.survivor)

    def test_merge_repoints_mentions_on_pending_records(self):
        mention = make_compound_mention(
            resolved_to=self.duplicate,
            extracted_record=make_extracted_record(review_state=ReviewState.PENDING),
        )

        merge_compounds(self.duplicate, self.survivor)

        mention.refresh_from_db()
        self.assertEqual(mention.resolved_to, self.survivor)

    def test_merge_repoints_fingerprints(self):
        fingerprint = make_compound_fingerprint(compound=self.duplicate)

        merge_compounds(self.duplicate, self.survivor)

        fingerprint.refresh_from_db()
        self.assertEqual(fingerprint.compound, self.survivor)

    def test_merge_refuses_when_both_have_a_fingerprint_of_one_type(self):
        make_compound_fingerprint(compound=self.duplicate, fingerprint_type="morgan2")
        make_compound_fingerprint(compound=self.survivor, fingerprint_type="morgan2")

        with self.assertRaisesMessage(ValueError, "fingerprint"):
            merge_compounds(self.duplicate, self.survivor)

        self.assertTrue(Compound.objects.filter(id=self.duplicate.id).exists())
        self.assertEqual(CompoundFingerprint.objects.count(), 2)

    def test_merging_a_compound_into_itself_raises(self):
        with self.assertRaises(ValueError):
            merge_compounds(self.survivor, self.survivor)

    def test_merge_records_a_snapshot_of_the_deleted_row(self):
        merge = merge_compounds(self.duplicate, self.survivor)

        self.assertIn(self.duplicate.name, merge.merged_from_repr)
        self.assertIn(self.duplicate.inchikey, merge.merged_from_repr)

    def test_merge_repoints_prediction_targets(self):
        # A pollutant someone has already asked about is exactly the compound
        # most likely to have a duplicate worth folding away.
        as_substrate = make_prediction_request(target_substrate=self.duplicate)
        as_product = make_prediction_request(target_product=self.duplicate)
        duplicate_id = self.duplicate.id

        merge_compounds(self.duplicate, self.survivor)

        as_substrate.refresh_from_db()
        as_product.refresh_from_db()
        self.assertEqual(as_substrate.target_substrate, self.survivor)
        self.assertEqual(as_product.target_product, self.survivor)
        self.assertFalse(Compound.objects.filter(id=duplicate_id).exists())

    def test_chained_merge_keeps_the_earlier_audit_row(self):
        third = make_compound()
        first = merge_compounds(self.duplicate, self.survivor)
        first_repr = first.merged_from_repr

        merge_compounds(self.survivor, third)

        first.refresh_from_db()
        self.assertEqual(first.merged_into_compound, third)
        self.assertEqual(first.merged_from_repr, first_repr)
        self.assertEqual(EntityMerge.objects.count(), 2)


class MergeCommandTests(TestCase):
    def test_command_merges_by_id(self):
        duplicate = make_enzyme()
        survivor = make_enzyme()
        observation = make_observation(enzyme=duplicate)

        call_command(
            "merge_entities", "enzyme", duplicate.id, survivor.id, reason="same"
        )

        observation.refresh_from_db()
        self.assertEqual(observation.enzyme, survivor)
        self.assertEqual(EntityMerge.objects.get().reason, "same")

    def test_command_reports_a_service_error_as_a_command_error(self):
        enzyme = make_enzyme()

        with self.assertRaises(CommandError):
            call_command("merge_entities", "enzyme", enzyme.id, enzyme.id)

    def test_command_reports_a_missing_id(self):
        enzyme = make_enzyme()

        with self.assertRaises(CommandError):
            call_command("merge_entities", "compound", 999999, enzyme.id)
