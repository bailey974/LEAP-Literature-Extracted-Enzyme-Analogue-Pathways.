from django.test import SimpleTestCase

from leap.models import normalise_text
from leap.models.enums import ActivityResult, NegativeOrigin, ReviewState


class EnumTests(SimpleTestCase):
    def test_activity_result_members(self):
        self.assertEqual(
            [c.name for c in ActivityResult],
            ["ACTIVE", "WEAK", "INACTIVE", "UNKNOWN"],
        )

    def test_values_are_lowercase_names(self):
        self.assertEqual(ActivityResult.INACTIVE.value, "inactive")
        self.assertEqual(ActivityResult.INACTIVE.label, "Inactive")

    def test_negative_origin_separates_reported_from_synthetic(self):
        self.assertIn(NegativeOrigin.REPORTED_INACTIVE, NegativeOrigin)
        self.assertIn(NegativeOrigin.SYNTHETIC_RANDOM, NegativeOrigin)

    def test_review_state_has_unresolved_approval(self):
        self.assertIn("APPROVED_UNRESOLVED", [c.name for c in ReviewState])


class NormaliseTextTests(SimpleTestCase):
    def test_lowercases_trims_and_collapses_whitespace(self):
        self.assertEqual(normalise_text("  Laccase   A "), "laccase a")

    def test_collapses_tabs_and_newlines(self):
        self.assertEqual(normalise_text("Lac\tcase\n\nA"), "lac case a")
