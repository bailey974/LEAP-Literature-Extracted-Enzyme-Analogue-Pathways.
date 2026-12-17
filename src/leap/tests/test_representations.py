from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from leap.models import (
    CompoundFingerprint,
    ModelKind,
    ModelVersion,
    ProteinEmbedding,
)
from leap.tests.factories import (
    make_compound,
    make_compound_fingerprint,
    make_enzyme,
    make_model_version,
    make_protein_embedding,
)


class ModelVersionTests(TestCase):
    def test_same_kind_name_and_version_is_rejected(self):
        ModelVersion.objects.create(
            kind=ModelKind.EXTRACTION_LLM, name="qwen3-4b", version="1"
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            ModelVersion.objects.create(
                kind=ModelKind.EXTRACTION_LLM, name="qwen3-4b", version="1"
            )

    def test_same_name_different_version_is_allowed(self):
        ModelVersion.objects.create(
            kind=ModelKind.EXTRACTION_LLM, name="qwen3-4b", version="1"
        )
        ModelVersion.objects.create(
            kind=ModelKind.EXTRACTION_LLM, name="qwen3-4b", version="2-qlora"
        )
        self.assertEqual(ModelVersion.objects.count(), 2)


class ProteinEmbeddingTests(TestCase):
    def test_one_embedding_per_enzyme_and_model_version(self):
        enzyme = make_enzyme()
        version = make_model_version()
        make_protein_embedding(enzyme=enzyme, model_version=version)
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_protein_embedding(enzyme=enzyme, model_version=version)

    def test_two_model_versions_may_embed_the_same_enzyme(self):
        enzyme = make_enzyme()
        make_protein_embedding(enzyme=enzyme)
        make_protein_embedding(enzyme=enzyme)
        self.assertEqual(ProteinEmbedding.objects.filter(enzyme=enzyme).count(), 2)

    def test_deleting_the_enzyme_deletes_its_embeddings(self):
        embedding = make_protein_embedding()
        embedding.enzyme.delete()
        self.assertEqual(ProteinEmbedding.objects.count(), 0)

    def test_a_model_version_with_embeddings_cannot_be_deleted(self):
        embedding = make_protein_embedding()
        with self.assertRaises(ProtectedError):
            embedding.model_version.delete()


class CompoundFingerprintTests(TestCase):
    def test_one_fingerprint_per_compound_and_type(self):
        compound = make_compound()
        make_compound_fingerprint(compound=compound, fingerprint_type="morgan2")
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_compound_fingerprint(compound=compound, fingerprint_type="morgan2")

    def test_a_compound_may_have_fingerprints_of_different_types(self):
        compound = make_compound()
        make_compound_fingerprint(compound=compound, fingerprint_type="morgan2")
        make_compound_fingerprint(compound=compound, fingerprint_type="maccs")
        self.assertEqual(compound.fingerprints.count(), 2)

    def test_bits_round_trip_as_bytes(self):
        bits = bytes(range(256))
        fingerprint = make_compound_fingerprint(bits=bits)
        fingerprint.refresh_from_db()
        self.assertEqual(fingerprint.bits, bits)
        stored = CompoundFingerprint.objects.get(pk=fingerprint.pk)
        self.assertEqual(bytes(stored.bits), bits)

    def test_deleting_the_compound_deletes_its_fingerprints(self):
        fingerprint = make_compound_fingerprint()
        fingerprint.compound.delete()
        self.assertEqual(CompoundFingerprint.objects.count(), 0)
