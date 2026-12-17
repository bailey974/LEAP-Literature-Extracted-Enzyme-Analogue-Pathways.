"""What a reviewer decided about one extracted record.

The table is append-only: reversing a decision means adding another row, never
editing the one before it, and `ExtractedRecord.review_state` mirrors the
latest. `field_changes` is the only input to the extraction-accuracy metric,
so clean() keeps it to the fields the model was actually asked to produce.

`clean()` is not called by `objects.create()` -- Django only runs it from
`full_clean()`. The service path in `leap.services.curation` and the admin's
forms both call `full_clean`, so every row a person or the application writes
is validated; a row built straight through the ORM in a test or a data
migration is not.
"""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from .base import TimeStamped
from .enums import RejectionReason, ReviewDecisionType
from .extraction import ExtractedRecord
from .observations import Observation


class ReviewDecision(TimeStamped):
    # The verbatim fields of ExtractedRecord, and nothing else. Changing a
    # mention's resolved_to is entity resolution rather than an extraction
    # error, and it is already recorded on the mention, so it is deliberately
    # absent: counting it would make the model look wrong for work it was
    # never asked to do (spec 7.3).
    CHANGEABLE_FIELDS = frozenset(
        {
            "enzyme_text",
            "substrate_text",
            "product_text",
            "organism_text",
            "activity_text",
            "activity_guess",
            "conditions_raw",
        }
    )

    # Every entry carries all three: `corrected` is what reconstruction
    # applies, and `original` is what the correction-rate metric compares it
    # against. A half-filled entry breaks both.
    CHANGE_KEYS = ("field", "original", "corrected")

    extracted_record = models.ForeignKey(ExtractedRecord, on_delete=models.PROTECT)
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    decision = models.CharField(max_length=30, choices=ReviewDecisionType.choices)
    rejection_reason = models.CharField(
        max_length=30, choices=RejectionReason.choices, blank=True
    )
    note = models.TextField(blank=True)
    # A list of {"field": str, "original": Any, "corrected": Any}.
    field_changes = models.JSONField(default=list, blank=True)
    # The observation values the reviewer supplied when they approved --
    # `activity`, `negative_origin`, any assay conditions. An approval can be
    # deferred until the mentions resolve, and ExtractedRecord keeps only the
    # model's guess, so without this the reviewer's verdict that a paper
    # reports the enzyme as tested and inactive would exist nowhere and
    # promotion would have nothing to write. See services.curation.
    intended_observation = models.JSONField(default=dict, blank=True)
    # Null while the record's mentions are unresolved; filled in by
    # leap.services.curation.promote_record once they resolve.
    observation = models.OneToOneField(
        Observation, null=True, blank=True, on_delete=models.PROTECT
    )

    @classmethod
    def is_changeable_field(cls, name) -> bool:
        """True for a verbatim record field or one `conditions_raw` key.

        A conditions correction is recorded per key, as `conditions_raw.ph`,
        so the metric is per-condition rather than all-or-nothing on one blob.
        """
        if name in cls.CHANGEABLE_FIELDS:
            return True
        field, _, key = str(name).partition(".")
        return field == "conditions_raw" and bool(key)

    def clean(self):
        super().clean()
        if not isinstance(self.field_changes, list):
            raise ValidationError(
                {"field_changes": "Expected a list of field changes."}
            )
        problems = []
        for change in self.field_changes:
            if not isinstance(change, dict):
                problems.append(f"A change must be a mapping: {change!r}.")
                continue
            missing = [key for key in self.CHANGE_KEYS if key not in change]
            if missing:
                problems.append(f"A change needs {', '.join(missing)}: {change!r}.")
            if "field" in change and not self.is_changeable_field(change["field"]):
                problems.append(f"{change['field']} is not a reviewable field.")
        if problems:
            raise ValidationError({"field_changes": problems})

    def __str__(self):
        return f"{self.decision} on record {self.extracted_record_id}"
