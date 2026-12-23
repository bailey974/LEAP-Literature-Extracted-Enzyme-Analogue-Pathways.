"""Querysets that define the label sets.

These methods are the single definition of "positive", "real negative" and so
on. The dashboard, the training pipeline and the graph projection all go
through them, so nothing else should filter on `activity` directly.
"""

from django.db import models

from .models.enums import ActivityResult, DataSource, NegativesUsed


class ObservationQuerySet(models.QuerySet):
    def current(self):
        """Rows that have not been superseded by a later correction."""
        return self.filter(is_current=True)

    def positives(self):
        return self.filter(activity=ActivityResult.ACTIVE)

    def negatives(self):
        """Every inactive result. Real and synthetic negatives split this set."""
        return self.filter(activity=ActivityResult.INACTIVE)

    def real_negatives(self):
        """Inactive results reported by a source other than the generator.

        Weak results are deliberately left out: synthetic negatives have no
        weak counterpart, so mixing them in would blur the comparison the
        project is built on. See weak().
        """
        return self.negatives().exclude(source=DataSource.SYNTHETIC)

    def synthetic_negatives(self):
        return self.negatives().filter(source=DataSource.SYNTHETIC)

    def weak(self):
        return self.filter(activity=ActivityResult.WEAK)

    def for_negatives_used(self, value):
        """The negative examples a model trained with `value` would see.

        Raises ValueError for anything that is not a NegativesUsed member.
        Returning an empty set instead would read as "real negatives did not
        help" rather than as the typo it is, in the one arm the whole project
        turns on.
        """
        if value == NegativesUsed.SYNTHETIC_ONLY:
            return self.synthetic_negatives()
        if value == NegativesUsed.REAL_ONLY:
            return self.real_negatives()
        if value == NegativesUsed.COMBINED:
            return self.negatives()
        if value == NegativesUsed.NONE:
            return self.none()
        raise ValueError(f"Unknown negatives_used: {value!r}")
