"""The two review transitions: approval with promotion, and supersession."""

from unittest import mock

from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.test import TestCase

from leap.models import (
    ActivityResult,
    DataSource,
    NegativeOrigin,
    Observation,
    RejectionReason,
    ReviewDecision,
    ReviewDecisionType,
    ReviewState,
)
from leap.services import curation
from leap.services.curation import approve_record, promote_record, reject_record

from .factories import (
    make_compound_mention,
    make_extraction_run,
    make_paper,
    make_record_with_mentions,
    make_user,
    resolve_mentions,
)

# What the reviewer confirmed, in observation terms: the default record reads
# "no activity detected", which is the kind of negative this project is for.
INACTIVE = {
    "activity": ActivityResult.INACTIVE,
    "negative_origin": NegativeOrigin.REPORTED_INACTIVE,
}


class ApproveRecordTests(TestCase):
    def setUp(self):
        self.reviewer = make_user()

    def test_approving_with_resolved_mentions_creates_an_observation(self):
        record = make_record_with_mentions()
        decision = approve_record(record, self.reviewer, **INACTIVE)
        record.refresh_from_db()
        self.assertEqual(record.review_state, ReviewState.APPROVED)
        self.assertEqual(Observation.objects.count(), 1)
        self.assertEqual(decision.observation, Observation.objects.get())
        self.assertEqual(decision.decision, ReviewDecisionType.APPROVE)

    def test_the_observation_takes_its_entities_from_the_resolved_mentions(self):
        record = make_record_with_mentions()
        approve_record(record, self.reviewer, **INACTIVE)
        observation = Observation.objects.get()
        self.assertEqual(
            observation.enzyme, record.enzymementions.get().resolved_to
        )
        self.assertEqual(
            observation.substrate, record.compoundmentions.get().resolved_to
        )

    def test_the_observation_records_where_it_came_from(self):
        record = make_record_with_mentions()
        approve_record(record, self.reviewer, **INACTIVE)
        observation = Observation.objects.get()
        self.assertEqual(observation.source, DataSource.LITERATURE)
        self.assertEqual(observation.extracted_record, record)
        self.assertEqual(observation.paper, record.paper)
        self.assertTrue(observation.is_current)

    def test_approving_with_an_unresolved_mention_creates_no_observation(self):
        record = make_record_with_mentions(enzyme_resolved=False)
        decision = approve_record(record, self.reviewer, **INACTIVE)
        record.refresh_from_db()
        self.assertEqual(record.review_state, ReviewState.APPROVED_UNRESOLVED)
        self.assertIsNone(decision.observation)
        self.assertEqual(Observation.objects.count(), 0)

    def test_an_unresolved_substrate_also_defers_the_observation(self):
        record = make_record_with_mentions(substrate_resolved=False)
        approve_record(record, self.reviewer, **INACTIVE)
        record.refresh_from_db()
        self.assertEqual(record.review_state, ReviewState.APPROVED_UNRESOLVED)
        self.assertEqual(Observation.objects.count(), 0)

    def test_corrections_are_recorded_as_an_approval_with_edits(self):
        record = make_record_with_mentions()
        decision = approve_record(
            record,
            self.reviewer,
            field_changes=[
                {
                    "field": "activity_text",
                    "original": "no activity detected",
                    "corrected": "no degradation after 24 h",
                }
            ],
            **INACTIVE,
        )
        self.assertEqual(decision.decision, ReviewDecisionType.APPROVE_WITH_EDITS)
        self.assertEqual(len(decision.field_changes), 1)

    def test_an_unreviewable_field_change_leaves_no_approval_behind(self):
        record = make_record_with_mentions()
        with self.assertRaises(ValidationError):
            approve_record(
                record,
                self.reviewer,
                field_changes=[
                    {"field": "resolved_to", "original": None, "corrected": 1}
                ],
                **INACTIVE,
            )
        record.refresh_from_db()
        self.assertEqual(record.review_state, ReviewState.PENDING)
        self.assertEqual(ReviewDecision.objects.count(), 0)
        self.assertEqual(Observation.objects.count(), 0)

    def test_an_observation_the_database_refuses_leaves_no_approval_behind(self):
        # An inactive result with no stated origin breaks a check constraint.
        record = make_record_with_mentions()
        with self.assertRaises(IntegrityError):
            approve_record(
                record,
                self.reviewer,
                activity=ActivityResult.INACTIVE,
                negative_origin="",
            )
        record.refresh_from_db()
        self.assertEqual(record.review_state, ReviewState.PENDING)
        self.assertEqual(ReviewDecision.objects.count(), 0)

    def test_a_failure_after_the_state_change_rolls_the_whole_thing_back(self):
        # Supersession is the last step, so a failure there is the one that
        # can leave the record saved as APPROVED. The patch is the only way to
        # reach that path; what it proves is worth it. Note the assertion
        # before refresh_from_db: a view that catches the error and re-renders
        # from this instance must not be told the record was approved when the
        # rolled-back row says PENDING.
        record = make_record_with_mentions()
        with mock.patch.object(
            curation, "_supersede_earlier_runs", side_effect=RuntimeError("boom")
        ):
            with self.assertRaises(RuntimeError):
                approve_record(record, self.reviewer, **INACTIVE)
        self.assertEqual(record.review_state, ReviewState.PENDING)
        record.refresh_from_db()
        self.assertEqual(record.review_state, ReviewState.PENDING)
        self.assertEqual(ReviewDecision.objects.count(), 0)
        self.assertEqual(Observation.objects.count(), 0)

    def test_an_unresolved_product_still_earns_its_observation(self):
        # "Unidentified metabolite" is the normal case in a degradation paper,
        # and Observation.product is nullable for exactly that. Waiting for a
        # product mention nobody can ever resolve would park the record with
        # everything that matters already resolved.
        record = make_record_with_mentions(product_text="unidentified metabolite")
        make_compound_mention(
            surface_text=record.product_text,
            paper=record.paper,
            extracted_record=record,
            resolved_to=None,
        )

        approve_record(record, self.reviewer, **INACTIVE)

        record.refresh_from_db()
        self.assertEqual(record.review_state, ReviewState.APPROVED)
        observation = Observation.objects.get()
        self.assertIsNone(observation.product)

    def test_approving_a_record_that_already_has_an_observation_raises(self):
        record = make_record_with_mentions()
        approve_record(record, self.reviewer, **INACTIVE)
        with self.assertRaises(ValueError):
            approve_record(record, self.reviewer, **INACTIVE)
        record.refresh_from_db()
        self.assertEqual(record.review_state, ReviewState.APPROVED)
        self.assertEqual(Observation.objects.count(), 1)
        self.assertEqual(ReviewDecision.objects.count(), 1)


class PromoteRecordTests(TestCase):
    def setUp(self):
        self.reviewer = make_user()
        self.record = make_record_with_mentions(enzyme_resolved=False)
        approve_record(self.record, self.reviewer, **INACTIVE)

    def test_promoting_after_resolution_creates_the_observation(self):
        resolve_mentions(self.record)
        observation = promote_record(self.record, **INACTIVE)
        self.record.refresh_from_db()
        self.assertEqual(self.record.review_state, ReviewState.APPROVED)
        self.assertEqual(Observation.objects.count(), 1)
        self.assertEqual(observation.extracted_record, self.record)
        self.assertEqual(
            observation.enzyme, self.record.enzymementions.get().resolved_to
        )

    def test_promoting_attaches_the_observation_to_the_approving_decision(self):
        resolve_mentions(self.record)
        observation = promote_record(self.record, **INACTIVE)
        decision = ReviewDecision.objects.get(extracted_record=self.record)
        self.assertEqual(decision.observation, observation)

    def test_promoting_twice_creates_only_one_observation(self):
        resolve_mentions(self.record)
        first = promote_record(self.record, **INACTIVE)
        second = promote_record(self.record, **INACTIVE)
        self.assertEqual(Observation.objects.count(), 1)
        self.assertEqual(first.pk, second.pk)

    def test_the_reviewers_verdict_survives_the_wait_for_resolution(self):
        # The reviewer said this paper reports the enzyme as tested and
        # inactive. Nothing else on the record says so -- ExtractedRecord only
        # holds the LLM's guess -- so losing it at approval time would leave
        # promotion with no activity to write and a constraint to break.
        resolve_mentions(self.record)

        observation = promote_record(self.record)

        self.assertEqual(observation.activity, ActivityResult.INACTIVE)
        self.assertEqual(
            observation.negative_origin, NegativeOrigin.REPORTED_INACTIVE
        )

    def test_the_approval_verdict_is_stored_on_the_decision(self):
        decision = ReviewDecision.objects.get(extracted_record=self.record)
        self.assertEqual(decision.intended_observation, INACTIVE)

    def test_values_given_at_promotion_beat_the_stored_verdict(self):
        # A second look before promotion is still allowed to change the call.
        resolve_mentions(self.record)

        observation = promote_record(
            self.record, activity=ActivityResult.ACTIVE, negative_origin=""
        )

        self.assertEqual(observation.activity, ActivityResult.ACTIVE)
        self.assertEqual(observation.negative_origin, "")

    def test_promoting_an_unresolved_record_raises(self):
        with self.assertRaises(ValueError):
            promote_record(self.record, **INACTIVE)
        self.assertEqual(Observation.objects.count(), 0)

    def test_promoting_a_pending_record_raises(self):
        pending = make_record_with_mentions()
        with self.assertRaises(ValueError):
            promote_record(pending, **INACTIVE)
        self.assertEqual(Observation.objects.count(), 0)

    def test_promoting_a_rejected_record_raises(self):
        rejected = make_record_with_mentions()
        reject_record(rejected, self.reviewer, RejectionReason.NOT_AN_EXPERIMENT)
        with self.assertRaises(ValueError):
            promote_record(rejected, **INACTIVE)
        self.assertEqual(Observation.objects.count(), 0)


class RejectRecordTests(TestCase):
    def setUp(self):
        self.reviewer = make_user()

    def test_rejecting_records_the_reason_and_leaves_no_observation(self):
        record = make_record_with_mentions()
        decision = reject_record(
            record,
            self.reviewer,
            RejectionReason.UNSUPPORTED_BY_TEXT,
            note="Table 3 says the opposite.",
        )
        record.refresh_from_db()
        self.assertEqual(record.review_state, ReviewState.REJECTED)
        self.assertEqual(decision.decision, ReviewDecisionType.REJECT)
        self.assertEqual(
            decision.rejection_reason, RejectionReason.UNSUPPORTED_BY_TEXT
        )
        self.assertEqual(decision.note, "Table 3 says the opposite.")
        self.assertIsNone(decision.observation)
        self.assertEqual(Observation.objects.count(), 0)

    def test_a_rejection_carries_no_field_changes(self):
        record = make_record_with_mentions()
        decision = reject_record(record, self.reviewer, RejectionReason.DUPLICATE)
        self.assertEqual(decision.field_changes, [])

    def test_rejecting_an_approved_record_retires_its_observation(self):
        # Spec 7.3: a reversal is a new decision, and the latest wins. A
        # reviewer who approved in error must be able to get the row out of
        # the validated dataset.
        record = make_record_with_mentions()
        observation = approve_record(record, self.reviewer, **INACTIVE).observation
        reject_record(record, self.reviewer, RejectionReason.WRONG_ENTITY)
        record.refresh_from_db()
        observation.refresh_from_db()
        self.assertEqual(record.review_state, ReviewState.REJECTED)
        self.assertFalse(observation.is_current)
        self.assertEqual(Observation.objects.current().count(), 0)
        self.assertEqual(ReviewDecision.objects.count(), 2)

    def test_re_approving_after_a_rejection_reinstates_the_same_observation(self):
        record = make_record_with_mentions()
        first = approve_record(record, self.reviewer, **INACTIVE).observation
        reject_record(record, self.reviewer, RejectionReason.WRONG_ENTITY)
        record.refresh_from_db()
        second = approve_record(record, self.reviewer, **INACTIVE).observation
        record.refresh_from_db()
        self.assertEqual(first, second)
        self.assertEqual(Observation.objects.count(), 1)
        self.assertTrue(second.is_current)
        self.assertEqual(record.review_state, ReviewState.APPROVED)

    def test_re_approving_with_a_new_verdict_applies_it_to_the_reinstated_row(self):
        # The reviewer changed their mind about the result itself, not only
        # about whether to approve. Keeping the old activity would put a
        # reported negative into the dataset as a positive.
        record = make_record_with_mentions()
        approve_record(record, self.reviewer, activity=ActivityResult.ACTIVE)
        reject_record(record, self.reviewer, RejectionReason.WRONG_ENTITY)
        record.refresh_from_db()
        observation = approve_record(record, self.reviewer, **INACTIVE).observation
        observation.refresh_from_db()
        self.assertEqual(observation.activity, ActivityResult.INACTIVE)
        self.assertEqual(
            observation.negative_origin, NegativeOrigin.REPORTED_INACTIVE
        )
        self.assertTrue(observation.is_current)

    def test_re_approving_cannot_overwrite_the_observations_provenance(self):
        record = make_record_with_mentions()
        approve_record(record, self.reviewer, **INACTIVE)
        reject_record(record, self.reviewer, RejectionReason.WRONG_ENTITY)
        record.refresh_from_db()
        observation = approve_record(
            record, self.reviewer, source=DataSource.SYNTHETIC, **INACTIVE
        ).observation
        observation.refresh_from_db()
        self.assertEqual(observation.source, DataSource.LITERATURE)

    def test_approving_a_record_that_is_already_approved_raises(self):
        record = make_record_with_mentions()
        approve_record(record, self.reviewer, **INACTIVE)
        record.refresh_from_db()
        with self.assertRaises(ValueError):
            approve_record(record, self.reviewer, **INACTIVE)


class SupersessionTests(TestCase):
    """Two runs over one paper are one experiment reported twice."""

    def setUp(self):
        self.reviewer = make_user()
        self.paper = make_paper()
        self.first_run = make_extraction_run(paper=self.paper)
        self.second_run = make_extraction_run(paper=self.paper)

    def approve_on(self, run, **overrides):
        record = make_record_with_mentions(extraction_run=run, **overrides)
        approve_record(record, self.reviewer, **INACTIVE)
        return record

    def current_count(self, match_key):
        """Current observations of the experiment `match_key` identifies."""
        return (
            Observation.objects.current()
            .filter(extracted_record__match_key=match_key)
            .count()
        )

    def test_approving_a_rerun_record_supersedes_the_earlier_one(self):
        old_record = self.approve_on(self.first_run)
        old_observation = Observation.objects.get(extracted_record=old_record)
        new_record = self.approve_on(self.second_run)

        old_record.refresh_from_db()
        old_observation.refresh_from_db()
        new_record.refresh_from_db()
        self.assertEqual(old_record.match_key, new_record.match_key)
        self.assertEqual(old_record.review_state, ReviewState.SUPERSEDED)
        self.assertFalse(old_observation.is_current)
        self.assertEqual(new_record.review_state, ReviewState.APPROVED)
        self.assertEqual(Observation.objects.current().count(), 1)

    def test_rejecting_the_newer_run_restores_the_run_it_superseded(self):
        # The newer reading was a misread. The earlier one was retired only
        # because the newer one replaced it, so with the newer one gone the
        # experiment must not disappear from the dataset.
        old_record = self.approve_on(self.first_run)
        new_record = self.approve_on(self.second_run)
        reject_record(new_record, self.reviewer, RejectionReason.WRONG_ENTITY)

        old_record.refresh_from_db()
        old_observation = Observation.objects.get(extracted_record=old_record)
        self.assertEqual(old_record.review_state, ReviewState.APPROVED)
        self.assertTrue(old_observation.is_current)
        self.assertEqual(self.current_count(old_record.match_key), 1)

    def test_a_matching_record_in_the_same_run_is_not_superseded(self):
        first = self.approve_on(self.first_run)
        second = self.approve_on(self.first_run)

        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.match_key, second.match_key)
        self.assertEqual(first.review_state, ReviewState.APPROVED)
        self.assertEqual(second.review_state, ReviewState.APPROVED)
        self.assertEqual(Observation.objects.current().count(), 2)

    def test_the_same_pair_from_a_different_paper_is_not_superseded(self):
        # Two papers reporting one pair are two pieces of evidence.
        first = self.approve_on(self.first_run)
        other_run = make_extraction_run(paper=make_paper())
        second = self.approve_on(other_run)

        first.refresh_from_db()
        second.refresh_from_db()
        self.assertNotEqual(first.match_key, second.match_key)
        self.assertEqual(first.review_state, ReviewState.APPROVED)
        self.assertEqual(Observation.objects.current().count(), 2)

    def test_a_pending_record_from_an_earlier_run_is_not_superseded(self):
        pending = make_record_with_mentions(extraction_run=self.first_run)
        self.approve_on(self.second_run)

        pending.refresh_from_db()
        self.assertEqual(pending.review_state, ReviewState.PENDING)

    def test_approving_an_unresolved_rerun_leaves_the_earlier_one_current(self):
        # Supersession deduplicates observations, and there is nothing to
        # deduplicate until the rerun has one. Retiring the earlier record now
        # would drop a genuine reported experiment out of the dataset for as
        # long as a human takes to resolve the mentions.
        old_record = self.approve_on(self.first_run)
        old_observation = Observation.objects.get(extracted_record=old_record)
        new_record = make_record_with_mentions(
            extraction_run=self.second_run, enzyme_resolved=False
        )
        approve_record(new_record, self.reviewer, **INACTIVE)

        old_record.refresh_from_db()
        old_observation.refresh_from_db()
        new_record.refresh_from_db()
        self.assertEqual(old_record.match_key, new_record.match_key)
        self.assertEqual(new_record.review_state, ReviewState.APPROVED_UNRESOLVED)
        self.assertEqual(old_record.review_state, ReviewState.APPROVED)
        self.assertTrue(old_observation.is_current)
        self.assertEqual(self.current_count(old_record.match_key), 1)

    def test_promoting_the_rerun_completes_the_swap(self):
        # One current observation at every step, and never none: the rerun
        # takes over only once its own observation exists.
        old_record = self.approve_on(self.first_run)
        old_observation = Observation.objects.get(extracted_record=old_record)
        match_key = old_record.match_key
        self.assertEqual(self.current_count(match_key), 1)

        new_record = make_record_with_mentions(
            extraction_run=self.second_run, enzyme_resolved=False
        )
        approve_record(new_record, self.reviewer, **INACTIVE)
        self.assertEqual(self.current_count(match_key), 1)

        resolve_mentions(new_record)
        new_observation = promote_record(new_record, **INACTIVE)

        old_record.refresh_from_db()
        old_observation.refresh_from_db()
        new_record.refresh_from_db()
        self.assertEqual(old_record.review_state, ReviewState.SUPERSEDED)
        self.assertFalse(old_observation.is_current)
        self.assertEqual(new_record.review_state, ReviewState.APPROVED)
        self.assertTrue(new_observation.is_current)
        self.assertEqual(self.current_count(match_key), 1)

    def test_approving_an_older_run_last_retires_the_older_run(self):
        # Reruns happen because the model improved, so the newer run's reading
        # is the one to keep whatever order the reviewers got to the queue in.
        new_record = self.approve_on(self.second_run)
        new_observation = Observation.objects.get(extracted_record=new_record)
        old_record = self.approve_on(self.first_run)
        old_observation = Observation.objects.get(extracted_record=old_record)

        new_record.refresh_from_db()
        new_observation.refresh_from_db()
        old_record.refresh_from_db()
        old_observation.refresh_from_db()
        self.assertEqual(new_record.review_state, ReviewState.APPROVED)
        self.assertTrue(new_observation.is_current)
        self.assertEqual(old_record.review_state, ReviewState.SUPERSEDED)
        self.assertFalse(old_observation.is_current)
        self.assertEqual(self.current_count(old_record.match_key), 1)

    def test_promoting_an_older_run_last_retires_the_older_run(self):
        new_record = self.approve_on(self.second_run)
        new_observation = Observation.objects.get(extracted_record=new_record)
        old_record = make_record_with_mentions(
            extraction_run=self.first_run, enzyme_resolved=False
        )
        approve_record(old_record, self.reviewer, **INACTIVE)
        resolve_mentions(old_record)

        old_observation = promote_record(old_record)

        new_record.refresh_from_db()
        new_observation.refresh_from_db()
        old_record.refresh_from_db()
        self.assertEqual(new_record.review_state, ReviewState.APPROVED)
        self.assertTrue(new_observation.is_current)
        self.assertEqual(old_record.review_state, ReviewState.SUPERSEDED)
        self.assertFalse(old_observation.is_current)
        self.assertEqual(self.current_count(old_record.match_key), 1)

    def test_promoting_a_rerun_supersedes_a_record_approved_meanwhile(self):
        new_record = make_record_with_mentions(
            extraction_run=self.second_run, enzyme_resolved=False
        )
        approve_record(new_record, self.reviewer, **INACTIVE)
        old_record = self.approve_on(self.first_run)
        old_observation = Observation.objects.get(extracted_record=old_record)

        resolve_mentions(new_record)
        promote_record(new_record, **INACTIVE)

        old_record.refresh_from_db()
        old_observation.refresh_from_db()
        self.assertEqual(old_record.review_state, ReviewState.SUPERSEDED)
        self.assertFalse(old_observation.is_current)
        self.assertEqual(Observation.objects.current().count(), 1)
