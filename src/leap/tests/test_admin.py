from django.apps import apps
from django.contrib import admin
from django.test import RequestFactory, TestCase

from leap.models import EvidenceSnippet, ExtractedRecord, Observation, ReviewDecision

from .factories import (
    make_extracted_record,
    make_observation,
    make_snippet,
    make_user,
)


class AdminRegistrationTests(TestCase):
    def setUp(self):
        self.request = RequestFactory().get("/")
        self.request.user = make_user(is_superuser=True, is_staff=True)

    def assertReadOnly(self, model, instance):
        """The admin must offer neither the add nor the change form."""
        model_admin = admin.site._registry[model]
        self.assertFalse(model_admin.has_add_permission(self.request))
        self.assertFalse(model_admin.has_change_permission(self.request))
        self.assertFalse(model_admin.has_change_permission(self.request, instance))

    def test_every_leap_model_is_registered(self):
        registered = {model._meta.label for model in admin.site._registry}
        for model in apps.get_app_config("leap").get_models():
            with self.subTest(model=model._meta.label):
                self.assertIn(model._meta.label, registered)

    def test_extracted_records_cannot_be_changed_in_admin(self):
        # immutability is a design invariant, not a convention, so even a
        # superuser must not be offered the change form
        record = make_extracted_record()
        self.assertReadOnly(ExtractedRecord, record)
        record_admin = admin.site._registry[ExtractedRecord]
        self.assertTrue(record_admin.has_delete_permission(self.request, record))

    def test_evidence_snippets_cannot_be_written_in_admin(self):
        # a snippet is the LLM's own evidence; a hand-written one would make
        # a record look supported by text nobody extracted it from
        self.assertReadOnly(EvidenceSnippet, make_snippet())

    def test_review_decisions_cannot_be_written_in_admin(self):
        # field_changes is the sole input to the correction-rate metric and
        # the QLoRA before/after comparison, and the table is append-only
        decision = ReviewDecision.objects.create(
            extracted_record=make_extracted_record(), reviewer=self.request.user
        )
        self.assertReadOnly(ReviewDecision, decision)

    def test_observation_provenance_is_read_only_in_admin(self):
        # Relabelling a literature negative as SYNTHETIC_RANDOM passes every
        # check constraint and leaves no audit trail, and is_current belongs
        # to supersession alone. The rest of the row stays editable so a
        # curator can still fix an assay condition.
        observation = make_observation()
        observation_admin = admin.site._registry[Observation]
        # Read-only fields are read-only on the add form too, so a
        # hand-written row would save with source="" -- blank provenance,
        # which is what these fields exist to prevent.
        self.assertFalse(observation_admin.has_add_permission(self.request))
        self.assertTrue(
            observation_admin.has_change_permission(self.request, observation)
        )
        self.assertEqual(
            set(observation_admin.get_readonly_fields(self.request, observation)),
            {
                "is_current",
                "source",
                "negative_origin",
                "extracted_record",
                "paper",
                "data_import",
            },
        )
