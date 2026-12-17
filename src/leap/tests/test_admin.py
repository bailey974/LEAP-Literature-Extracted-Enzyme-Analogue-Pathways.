from django.apps import apps
from django.contrib import admin
from django.test import RequestFactory, TestCase

from leap.models import ExtractedRecord

from .factories import make_extracted_record, make_user


class AdminRegistrationTests(TestCase):
    def test_every_leap_model_is_registered(self):
        registered = {model._meta.label for model in admin.site._registry}
        for model in apps.get_app_config("leap").get_models():
            with self.subTest(model=model._meta.label):
                self.assertIn(model._meta.label, registered)

    def test_extracted_records_cannot_be_changed_in_admin(self):
        # immutability is a design invariant, not a convention, so even a
        # superuser must not be offered the change form
        request = RequestFactory().get("/")
        request.user = make_user(is_superuser=True, is_staff=True)
        record_admin = admin.site._registry[ExtractedRecord]
        self.assertFalse(record_admin.has_change_permission(request))
        record = make_extracted_record()
        self.assertFalse(record_admin.has_change_permission(request, record))
        self.assertFalse(record_admin.has_add_permission(request))
        self.assertTrue(record_admin.has_delete_permission(request, record))
