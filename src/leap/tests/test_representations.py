from django.db import IntegrityError, transaction
from django.test import TestCase

from leap.models import ModelKind, ModelVersion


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
