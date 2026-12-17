from django.core.exceptions import ValidationError
from django.db.models import ProtectedError
from django.test import TestCase

from leap.models import (
    ActivityResult,
    NegativeOrigin,
    RejectionReason,
    ReviewDecision,
    ReviewDecisionType,
)
from leap.services.curation import approve_record, reject_record

from .factories import make_extracted_record, make_record_with_mentions, make_user


def apply_changes(record, field_changes):
    """Rebuild the fields a reviewer approved from the record plus its changes.

    `conditions_raw.<key>` entries are applied inside the JSON blob, every
    other entry replaces a whole field. Reconstructing the approved values
    this way is the point of keeping the record immutable.
    """
    fields = {
        name: getattr(record, name) for name in ReviewDecision.CHANGEABLE_FIELDS
    }
    fields["conditions_raw"] = dict(fields["conditions_raw"])
    for change in field_changes:
        name, _, key = change["field"].partition(".")
        if key:
            fields[name][key] = change["corrected"]
        else:
            fields[name] = change["corrected"]
    return fields


class ReviewDecisionTests(TestCase):
    def test_an_approval_records_the_reviewer_and_the_record(self):
        record = make_extracted_record()
        reviewer = make_user()
        decision = ReviewDecision.objects.create(
            extracted_record=record,
            reviewer=reviewer,
            decision=ReviewDecisionType.APPROVE,
        )
        decision.refresh_from_db()
        self.assertEqual(decision.extracted_record, record)
        self.assertEqual(decision.reviewer, reviewer)
        self.assertEqual(decision.field_changes, [])
        self.assertEqual(decision.rejection_reason, "")
        self.assertEqual(decision.note, "")
        self.assertIsNone(decision.observation)

    def test_a_reviewed_record_cannot_be_deleted(self):
        record = make_extracted_record()
        ReviewDecision.objects.create(
            extracted_record=record,
            reviewer=make_user(),
            decision=ReviewDecisionType.APPROVE,
        )
        with self.assertRaises(ProtectedError):
            record.delete()

    def test_a_reviewer_with_decisions_cannot_be_deleted(self):
        reviewer = make_user()
        ReviewDecision.objects.create(
            extracted_record=make_extracted_record(),
            reviewer=reviewer,
            decision=ReviewDecisionType.APPROVE,
        )
        with self.assertRaises(ProtectedError):
            reviewer.delete()

    def test_reversing_a_decision_adds_a_row_rather_than_editing_one(self):
        record = make_record_with_mentions()
        reviewer = make_user()
        first = reject_record(record, reviewer, RejectionReason.DUPLICATE)
        second = approve_record(
            record,
            reviewer,
            activity=ActivityResult.INACTIVE,
            negative_origin=NegativeOrigin.REPORTED_INACTIVE,
        )
        first.refresh_from_db()
        self.assertEqual(ReviewDecision.objects.count(), 2)
        self.assertEqual(first.decision, ReviewDecisionType.REJECT)
        self.assertNotEqual(first.pk, second.pk)


class FieldChangesTests(TestCase):
    def make_decision(self, field_changes):
        return ReviewDecision(
            extracted_record=make_extracted_record(),
            reviewer=make_user(),
            decision=ReviewDecisionType.APPROVE_WITH_EDITS,
            field_changes=field_changes,
        )

    def test_a_change_to_a_verbatim_field_is_accepted(self):
        decision = self.make_decision(
            [{"field": "enzyme_text", "original": "lacase A", "corrected": "laccase A"}]
        )
        decision.full_clean()

    def test_a_change_to_an_unknown_field_is_rejected(self):
        decision = self.make_decision(
            [{"field": "enzyme_name", "original": "a", "corrected": "b"}]
        )
        with self.assertRaises(ValidationError):
            decision.full_clean()

    def test_a_resolution_change_is_not_a_field_change(self):
        # Resolving a mention is entity resolution, not an extraction error,
        # so it must not reach the correction-rate metric (spec 7.3).
        decision = self.make_decision(
            [{"field": "resolved_to", "original": None, "corrected": 7}]
        )
        with self.assertRaises(ValidationError):
            decision.full_clean()

    def test_a_conditions_subkey_change_is_accepted(self):
        decision = self.make_decision(
            [{"field": "conditions_raw.ph", "original": 5.0, "corrected": 7.0}]
        )
        decision.full_clean()

    def test_a_conditions_change_with_no_key_is_rejected(self):
        decision = self.make_decision(
            [{"field": "conditions_raw.", "original": 5.0, "corrected": 7.0}]
        )
        with self.assertRaises(ValidationError):
            decision.full_clean()

    def test_a_change_without_a_field_is_rejected(self):
        decision = self.make_decision([{"original": "a", "corrected": "b"}])
        with self.assertRaises(ValidationError):
            decision.full_clean()

    def test_a_change_without_a_corrected_value_is_rejected(self):
        # Nothing could reconstruct the approved record from this.
        decision = self.make_decision(
            [{"field": "enzyme_text", "original": "lacase A"}]
        )
        with self.assertRaises(ValidationError):
            decision.full_clean()

    def test_a_change_without_an_original_value_is_rejected(self):
        decision = self.make_decision(
            [{"field": "enzyme_text", "corrected": "laccase A"}]
        )
        with self.assertRaises(ValidationError):
            decision.full_clean()

    def test_a_change_that_is_not_a_mapping_is_rejected(self):
        decision = self.make_decision(["enzyme_text"])
        with self.assertRaises(ValidationError):
            decision.full_clean()

    def test_field_changes_must_be_a_list(self):
        decision = self.make_decision({"field": "enzyme_text"})
        with self.assertRaises(ValidationError):
            decision.full_clean()

    def test_applying_field_changes_reproduces_the_approved_record(self):
        record = make_extracted_record(
            enzyme_text="lacase A",
            substrate_text="bisphenol A",
            activity_text="no degradation observed",
            conditions_raw={"ph": 5.0, "temperature_c": 30},
        )
        approved = {
            "enzyme_text": "laccase A",
            "substrate_text": "bisphenol A",
            "product_text": "",
            "organism_text": "Trametes versicolor",
            "activity_text": "no degradation observed",
            "activity_guess": ActivityResult.INACTIVE,
            "conditions_raw": {"ph": 7.0, "temperature_c": 30},
        }
        decision = ReviewDecision.objects.create(
            extracted_record=record,
            reviewer=make_user(),
            decision=ReviewDecisionType.APPROVE_WITH_EDITS,
            field_changes=[
                {
                    "field": "enzyme_text",
                    "original": "lacase A",
                    "corrected": "laccase A",
                },
                {
                    "field": "organism_text",
                    "original": "",
                    "corrected": "Trametes versicolor",
                },
                {
                    "field": "activity_guess",
                    "original": "",
                    "corrected": ActivityResult.INACTIVE,
                },
                {"field": "conditions_raw.ph", "original": 5.0, "corrected": 7.0},
            ],
        )
        decision.refresh_from_db()
        record.refresh_from_db()
        self.assertEqual(apply_changes(record, decision.field_changes), approved)
