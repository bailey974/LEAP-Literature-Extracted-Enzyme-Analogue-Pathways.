from django.db import models


class JobStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    RUNNING = "running", "Running"
    SUCCEEDED = "succeeded", "Succeeded"
    FAILED = "failed", "Failed"


class ChunkKind(models.TextChoices):
    TEXT = "text", "Text"
    TABLE = "table", "Table"


class ActivityResult(models.TextChoices):
    ACTIVE = "active", "Active"
    WEAK = "weak", "Weak"
    INACTIVE = "inactive", "Inactive"
    UNKNOWN = "unknown", "Unknown"


class DataSource(models.TextChoices):
    LITERATURE = "literature", "Literature"
    BRENDA = "brenda", "Brenda"
    UNIPROT = "uniprot", "Uniprot"
    SYNTHETIC = "synthetic", "Synthetic"
    COMPUTED = "computed", "Computed"


class NegativeOrigin(models.TextChoices):
    REPORTED_INACTIVE = "reported_inactive", "Reported inactive"
    REPORTED_WEAK = "reported_weak", "Reported weak"
    CURATED_NEGATIVE = "curated_negative", "Curated negative"
    SYNTHETIC_RANDOM = "synthetic_random", "Synthetic random"
    SYNTHETIC_DECOY = "synthetic_decoy", "Synthetic decoy"


class ReviewState(models.TextChoices):
    PENDING = "pending", "Pending"
    APPROVED_UNRESOLVED = "approved_unresolved", "Approved unresolved"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"
    SUPERSEDED = "superseded", "Superseded"


class ReviewDecisionType(models.TextChoices):
    APPROVE = "approve", "Approve"
    APPROVE_WITH_EDITS = "approve_with_edits", "Approve with edits"
    REJECT = "reject", "Reject"


class RejectionReason(models.TextChoices):
    NOT_AN_EXPERIMENT = "not_an_experiment", "Not an experiment"
    UNSUPPORTED_BY_TEXT = "unsupported_by_text", "Unsupported by text"
    DUPLICATE = "duplicate", "Duplicate"
    WRONG_ENTITY = "wrong_entity", "Wrong entity"
    OUT_OF_SCOPE = "out_of_scope", "Out of scope"
    OTHER = "other", "Other"


class ResolutionMethod(models.TextChoices):
    MANUAL = "manual", "Manual"
    EXACT_MATCH = "exact_match", "Exact match"
    UNIPROT_API = "uniprot_api", "Uniprot api"
    PUBCHEM_API = "pubchem_api", "Pubchem api"
    RDKIT_PARSE = "rdkit_parse", "Rdkit parse"
    FUZZY = "fuzzy", "Fuzzy"
    LLM = "llm", "Llm"


class ModelKind(models.TextChoices):
    EXTRACTION_LLM = "extraction_llm", "Extraction llm"
    PROTEIN_EMBEDDER = "protein_embedder", "Protein embedder"
    CHEM_FINGERPRINT = "chem_fingerprint", "Chem fingerprint"
    GRAPH_SCORER = "graph_scorer", "Graph scorer"
    RERANKER = "reranker", "Reranker"


class ActivityMetric(models.TextChoices):
    KCAT = "kcat", "Kcat"
    KM = "km", "Km"
    KCAT_KM = "kcat_km", "Kcat km"
    SPECIFIC_ACTIVITY = "specific_activity", "Specific activity"
    PERCENT_DEGRADATION = "percent_degradation", "Percent degradation"
    RELATIVE_ACTIVITY = "relative_activity", "Relative activity"


class PredictionStatus(models.TextChoices):
    RESOLVING = "resolving", "Resolving"
    PENDING = "pending", "Pending"
    RUNNING = "running", "Running"
    SUCCEEDED = "succeeded", "Succeeded"
    FAILED = "failed", "Failed"


class NegativesUsed(models.TextChoices):
    SYNTHETIC_ONLY = "synthetic_only", "Synthetic only"
    REAL_ONLY = "real_only", "Real only"
    COMBINED = "combined", "Combined"
    NONE = "none", "None"


class SplitKind(models.TextChoices):
    TRAIN = "train", "Train"
    VALIDATION = "validation", "Validation"
    TEST = "test", "Test"
    HELD_OUT = "held_out", "Held out"


class GraphSyncMode(models.TextChoices):
    INCREMENTAL = "incremental", "Incremental"
    FULL = "full", "Full"
