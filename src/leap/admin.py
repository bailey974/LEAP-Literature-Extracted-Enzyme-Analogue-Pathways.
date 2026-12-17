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


class EvidenceSnippetInline(admin.TabularInline):
    model = EvidenceSnippet
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(ExtractedRecord)
class ExtractedRecordAdmin(admin.ModelAdmin):
    list_display = ("enzyme_text", "substrate_text", "activity_text", "review_state")
    list_filter = ("review_state",)
    inlines = [EvidenceSnippetInline]

    # An extracted record is immutable: it keeps the LLM's original output so
    # extraction accuracy stays measurable. Reviewers correct it through a
    # ReviewDecision, never by editing the record, so the admin is view-only.
    def has_change_permission(self, request, obj=None):
        return False

    # Records are what the model produced; a hand-made one would fake LLM
    # output and corrupt the extraction-accuracy figures. Delete stays allowed
    # so an admin can clear a junk run (reviewed records are PROTECTed anyway).
    def has_add_permission(self, request):
        return False


admin.site.register(EvidenceSnippet)


# Review
admin.site.register(ReviewDecision)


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
