from django.db import models


class TimeStamped(models.Model):
    """Adds created_at and updated_at to any model that inherits it."""

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


def normalise_text(text: str) -> str:
    """Lowercase, trim and collapse whitespace, for matching names."""
    return " ".join(text.lower().split())
