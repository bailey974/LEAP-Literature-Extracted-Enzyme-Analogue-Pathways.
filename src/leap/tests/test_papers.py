from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from leap.models import ChunkKind, DocumentChunk, IngestionJob, JobStatus, Paper

from .factories import make_chunk, make_ingestion_job, make_paper, make_user


class PaperTests(TestCase):
    def test_duplicate_sha256_is_rejected(self):
        make_paper(sha256="a" * 64)
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_paper(sha256="a" * 64)

    def test_two_papers_without_a_doi_are_allowed(self):
        make_paper(sha256="a" * 64, doi=None)
        make_paper(sha256="b" * 64, doi=None)
        self.assertEqual(Paper.objects.count(), 2)

    def test_duplicate_doi_is_rejected(self):
        make_paper(sha256="a" * 64, doi="10.1000/x")
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_paper(sha256="b" * 64, doi="10.1000/x")

    def test_a_duplicate_upload_fails_validation_rather_than_the_database(self):
        # Pins the half of the dedupe a user actually meets: an upload form
        # that validates gets a field error, not a 500 from the unique index.
        first = make_paper(sha256="a" * 64)
        duplicate = Paper(
            title="the same file again",
            sha256=first.sha256,
            doi=None,
            pdf="papers/again.pdf",
            uploaded_by=first.uploaded_by,
        )
        with self.assertRaises(ValidationError) as caught:
            duplicate.full_clean()
        self.assertIn("sha256", caught.exception.message_dict)

    def test_doi_is_normalised_on_save(self):
        paper = make_paper(doi="https://doi.org/10.1000/ABC")
        self.assertEqual(paper.doi, "10.1000/abc")

    def test_a_doi_pasted_with_a_prefix_matches_the_bare_one(self):
        make_paper(sha256="a" * 64, doi="10.1000/abc")
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_paper(sha256="b" * 64, doi="doi:10.1000/ABC")

    def test_a_missing_doi_stays_null(self):
        paper = make_paper(doi=None)
        self.assertIsNone(paper.doi)

    def test_factory_defaults_do_not_collide(self):
        make_paper()
        make_paper()
        self.assertEqual(Paper.objects.count(), 2)

    def test_uploader_with_papers_cannot_be_deleted(self):
        user = make_user()
        make_paper(uploaded_by=user)
        with self.assertRaises(ProtectedError):
            user.delete()


class IngestionJobTests(TestCase):
    def test_new_job_is_pending_with_no_chunks(self):
        job = IngestionJob.objects.create(paper=make_paper(), parser="pymupdf")
        self.assertEqual(job.status, JobStatus.PENDING)
        self.assertEqual(job.chunk_count, 0)

    def test_deleting_an_unextracted_paper_deletes_its_jobs_and_chunks(self):
        # Only an unextracted paper: an ExtractedRecord PROTECTs its run, and
        # the collector honours that even inside this cascade, so a paper the
        # LLM has read cannot be deleted at all. See Paper's docstring.
        chunk = make_chunk()
        chunk.paper.delete()
        self.assertEqual(IngestionJob.objects.count(), 0)
        self.assertEqual(DocumentChunk.objects.count(), 0)


class DocumentChunkTests(TestCase):
    def test_chunk_defaults_to_text_kind(self):
        self.assertEqual(make_chunk().kind, ChunkKind.TEXT)

    def test_ordinal_is_unique_within_an_ingestion_job(self):
        first = make_chunk(ordinal=0)
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_chunk(ordinal=0, ingestion_job=first.ingestion_job)

    def test_same_ordinal_in_a_second_job_is_allowed(self):
        # a re-ingestion produces its own chunk sequence
        first = make_chunk(ordinal=0)
        second_job = make_ingestion_job(paper=first.paper)
        make_chunk(ordinal=0, ingestion_job=second_job)
        self.assertEqual(DocumentChunk.objects.filter(paper=first.paper).count(), 2)
