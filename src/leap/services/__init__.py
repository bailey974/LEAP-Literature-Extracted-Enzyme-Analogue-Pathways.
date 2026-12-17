"""Workflow steps that span several models.

They live outside the models so the review transitions can be tested on their
own, rather than firing from a save() override.
"""
