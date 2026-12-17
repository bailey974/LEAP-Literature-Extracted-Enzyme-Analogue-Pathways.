"""Admin registrations.

The admin is the one way into this database that does not go through
`leap.services`, so anything the services guarantee has to be guarded here as
well. Three tables are therefore view-only -- `ExtractedRecord` and
`EvidenceSnippet` because they are the LLM's own output and the extraction
accuracy figures are computed from it, `ReviewDecision` because the table is
append-only and `field_changes` is the sole input to the correction-rate
metric -- and `Observation`'s provenance columns are read-only. Delete stays
allowed throughout, so an admin can still clear a junk run.
"""

from django.contrib import admin

from .models import (
    CandidateEvidence,
    CandidateResult,
    Compound,
    CompoundFingerprint,
    CompoundMention,
    DataImport,
    DatasetSnapshot,
    DocumentChunk,
    Enzyme,
    EnzymeMention,
    EntityMerge,
    EvaluationRun,
    EvidenceSnippet,
    ExtractedRecord,
    ExtractionRun,
    GraphSyncLog,
    IngestionJob,
    ModelVersion,
    Observation,
    Organism,
    Paper,
    PredictionRequest,
    ProteinEmbedding,
    ReviewDecision,
    SnapshotMembership,
)


# Papers
@admin.register(Paper)
class PaperAdmin(admin.ModelAdmin):
    list_display = ("title", "year", "doi", "uploaded_by")
    search_fields = ("title", "doi")


admin.site.register(IngestionJob)
admin.site.register(DocumentChunk)


# Extraction
admin.site.register(ExtractionRun)


class ReadOnlyAdmin(admin.ModelAdmin):
    """A view-only registration. Delete is left to the parent class."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class EvidenceSnippetInline(admin.TabularInline):
    model = EvidenceSnippet
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


# An extracted record is immutable: it keeps the LLM's original output so
# extraction accuracy stays measurable. Reviewers correct it through a
# ReviewDecision, never by editing the record, and a hand-made record would
# fake LLM output outright. Delete stays allowed so an admin can clear a junk
# run (reviewed records are PROTECTed anyway).
@admin.register(ExtractedRecord)
class ExtractedRecordAdmin(ReadOnlyAdmin):
    list_display = ("enzyme_text", "substrate_text", "activity_text", "review_state")
    list_filter = ("review_state",)
    inlines = [EvidenceSnippetInline]


# A snippet is the evidence the model cited for one field. Writing one by hand
# would make a record look supported by text nobody extracted it from, which
# is the same corruption as editing the record. The inline above is already
# read-only; this is the same table reached the other way.
@admin.register(EvidenceSnippet)
class EvidenceSnippetAdmin(ReadOnlyAdmin):
    list_display = ("field_name", "extracted_record", "page")


# Review


# Append-only by design: reversing a decision means adding another row.
# field_changes is the sole input to the per-field correction rate and the
# QLoRA before/after comparison, so an edited one silently rewrites the
# project's own accuracy figures.
@admin.register(ReviewDecision)
class ReviewDecisionAdmin(ReadOnlyAdmin):
    list_display = ("extracted_record", "reviewer", "decision", "created_at")
    list_filter = ("decision", "rejection_reason")


# Canonical entities
admin.site.register(Organism)
admin.site.register(Enzyme)
admin.site.register(Compound)
admin.site.register(EnzymeMention)
admin.site.register(CompoundMention)
admin.site.register(EntityMerge)


# Observations
admin.site.register(DataImport)


@admin.register(Observation)
class ObservationAdmin(admin.ModelAdmin):
    list_display = (
        "enzyme",
        "substrate",
        "activity",
        "source",
        "negative_origin",
        "is_current",
    )
    list_filter = ("activity", "source", "negative_origin", "is_current")
    # Where a row came from is not editable. Changing negative_origin from
    # REPORTED_INACTIVE to SYNTHETIC_RANDOM on a literature row passes every
    # check constraint -- the synthetic constraint only fires when
    # source=SYNTHETIC -- and leaves no audit trail, so one click would
    # relabel a genuine mined negative as a generated one and quietly answer
    # the project's research question wrong. is_current belongs to
    # supersession alone (see services.curation). The reviewed values stay
    # editable so a curator can still fix a misread pH.
    readonly_fields = (
        "is_current",
        "source",
        "negative_origin",
        "extracted_record",
        "paper",
        "data_import",
    )

    # Read-only fields are read-only on the add form too, so an Observation
    # typed in here would save with source="" -- blank provenance, which is
    # the anti-goal the source/negative_origin pair exists to prevent. An
    # observation comes from the curation service or from a DataImport; there
    # is no hand-written case to serve.
    def has_add_permission(self, request):
        return False


# Representations
admin.site.register(ModelVersion)
admin.site.register(ProteinEmbedding)
admin.site.register(CompoundFingerprint)


# Prediction
admin.site.register(PredictionRequest)
admin.site.register(CandidateResult)
admin.site.register(CandidateEvidence)


# Evaluation
admin.site.register(DatasetSnapshot)
admin.site.register(SnapshotMembership)
admin.site.register(EvaluationRun)


# Graph
admin.site.register(GraphSyncLog)
