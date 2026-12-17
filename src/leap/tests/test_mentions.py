from django.db.models import ProtectedError
from django.test import TestCase

from leap.models import (
    CompoundMention,
    EnzymeMention,
    ResolutionMethod,
    normalise_text,
)

from .factories import (
    make_compound,
    make_compound_mention,
    make_enzyme,
    make_enzyme_mention,
    make_extracted_record,
    make_user,
)


class MentionTests(TestCase):
    def test_normalised_text_is_populated_on_save(self):
        m = make_enzyme_mention(surface_text="  Laccase   from\tT. versicolor ")
        m.refresh_from_db()
        self.assertEqual(m.normalised_text, "laccase from t. versicolor")

    def test_surface_text_is_kept_verbatim(self):
        m = make_enzyme_mention(surface_text="  Laccase   A ")
        m.refresh_from_db()
        self.assertEqual(m.surface_text, "  Laccase   A ")

    def test_normalise_agrees_with_shared_helper(self):
        self.assertEqual(
            EnzymeMention.normalise("Lac\tcase\n\nA"), normalise_text("Lac\tcase\n\nA")
        )

    def test_normalised_text_follows_surface_text_on_resave(self):
        m = make_enzyme_mention(surface_text="Laccase A")
        m.surface_text = "Laccase B"
        m.save()
        m.refresh_from_db()
        self.assertEqual(m.normalised_text, "laccase b")

    def test_unresolved_mention_is_allowed(self):
        m = make_enzyme_mention(resolved_to=None)
        self.assertFalse(m.is_resolved)
        self.assertIsNone(m.resolved_to_id)

    def test_resolved_mention_reports_resolved(self):
        m = make_enzyme_mention(
            resolved_to=make_enzyme(), resolution_method=ResolutionMethod.EXACT_MATCH
        )
        self.assertTrue(m.is_resolved)

    def test_is_resolved_does_not_query_the_database(self):
        m = EnzymeMention.objects.get(pk=make_enzyme_mention().pk)
        with self.assertNumQueries(0):
            m.is_resolved

    def test_compound_mention_works_the_same_way(self):
        unresolved = make_compound_mention(resolved_to=None)
        resolved = make_compound_mention(resolved_to=make_compound())
        self.assertFalse(unresolved.is_resolved)
        self.assertTrue(resolved.is_resolved)
        self.assertEqual(
            unresolved.normalised_text, CompoundMention.normalise(unresolved.surface_text)
        )

    def test_mentions_are_reachable_from_the_entity(self):
        enzyme = make_enzyme()
        m = make_enzyme_mention(resolved_to=enzyme)
        self.assertEqual(list(enzyme.mentions.all()), [m])
        compound = make_compound()
        c = make_compound_mention(resolved_to=compound)
        self.assertEqual(list(compound.mentions.all()), [c])

    def test_resolved_entity_cannot_be_deleted_while_mentioned(self):
        enzyme = make_enzyme()
        make_enzyme_mention(resolved_to=enzyme)
        with self.assertRaises(ProtectedError):
            enzyme.delete()

    def test_mention_can_be_tied_to_a_record_or_just_a_paper(self):
        record = make_extracted_record()
        tied = make_enzyme_mention(paper=record.paper, extracted_record=record)
        loose = make_enzyme_mention()
        self.assertEqual(tied.extracted_record, record)
        self.assertIsNone(loose.extracted_record)

    def test_resolution_audit_fields_are_optional(self):
        m = make_enzyme_mention()
        self.assertEqual(m.resolution_method, "")
        self.assertIsNone(m.resolution_confidence)
        self.assertIsNone(m.resolved_by)
        self.assertIsNone(m.resolved_at)

    def test_resolver_can_be_recorded(self):
        user = make_user()
        m = make_enzyme_mention(
            resolved_to=make_enzyme(),
            resolution_method=ResolutionMethod.MANUAL,
            resolution_confidence=1.0,
            resolved_by=user,
        )
        m.refresh_from_db()
        self.assertEqual(m.resolved_by, user)

    def test_record_lists_its_enzyme_mentions(self):
        record = make_extracted_record()
        for _ in range(2):
            make_enzyme_mention(paper=record.paper, extracted_record=record)
        self.assertEqual(record.enzymementions.count(), 2)
        self.assertEqual(record.paper.enzymementions.count(), 2)

    def test_record_lists_its_compound_mentions(self):
        record = make_extracted_record()
        for _ in range(2):
            make_compound_mention(
                paper=record.paper, extracted_record=record, resolved_to=None
            )
        self.assertEqual(record.compoundmentions.count(), 2)
        self.assertEqual(record.paper.compoundmentions.count(), 2)
