from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from leap.models import ExtractedRecord, ReviewState

from .factories import make_chunk, make_extracted_record, make_snippet


class MatchKeyTests(TestCase):
    def test_match_key_normalises_case_and_whitespace(self):
        self.assertEqual(
            ExtractedRecord.build_match_key(7, "  Laccase   A ", "BISPHENOL a"),
            "7|laccase a|bisphenol a",
        )

    def test_save_populates_match_key(self):
        record = make_extracted_record(
            enzyme_text=" Laccase  A", substrate_text="Bisphenol A"
        )
        self.assertEqual(
            record.match_key, f"{record.paper_id}|laccase a|bisphenol a"
        )

    def test_save_keeps_an_explicit_match_key(self):
        record = make_extracted_record(match_key="custom")
        self.assertEqual(record.match_key, "custom")


class ExtractedRecordTests(TestCase):
    def test_new_record_is_pending(self):
        self.assertEqual(make_extracted_record().review_state, ReviewState.PENDING)

    def test_run_with_records_cannot_be_deleted(self):
        record = make_extracted_record()
        with self.assertRaises(ProtectedError), transaction.atomic():
            record.extraction_run.delete()


class EvidenceSnippetTests(TestCase):
    def test_offsets_matching_quote(self):
        chunk = make_chunk(text="no activity was detected for laccase A")
        snippet = make_snippet(
            chunk=chunk, quote="no activity", char_start=0, char_end=11
        )
        self.assertTrue(snippet.offsets_match_quote())

    def test_offsets_not_matching_quote(self):
        chunk = make_chunk(text="no activity was detected for laccase A")
        snippet = make_snippet(
            chunk=chunk, quote="no activity", char_start=5, char_end=16
        )
        self.assertFalse(snippet.offsets_match_quote())

    def test_chunk_with_snippets_cannot_be_deleted(self):
        snippet = make_snippet()
        with self.assertRaises(ProtectedError), transaction.atomic():
            snippet.chunk.delete()

    def test_snippet_requires_a_record(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_snippet(extracted_record_id=None)


class CheckEvidenceOffsetsCommandTests(TestCase):
    def test_command_reports_mismatched_snippets(self):
        chunk = make_chunk(text="no activity was detected for laccase A")
        good = make_snippet(chunk=chunk, quote="no activity", char_start=0, char_end=11)
        bad = make_snippet(chunk=chunk, quote="no activity", char_start=5, char_end=16)
        out = StringIO()
        with self.assertRaises(CommandError):
            call_command("check_evidence_offsets", stdout=out)
        expected = f"{bad.id}: {bad.field_name} on record {bad.extracted_record_id}"
        self.assertIn(expected, out.getvalue())
        self.assertNotIn(f"{good.id}: ", out.getvalue())

    def test_command_passes_when_all_offsets_match(self):
        make_snippet()
        out = StringIO()
        call_command("check_evidence_offsets", stdout=out)
        self.assertEqual(out.getvalue().strip(), "")
