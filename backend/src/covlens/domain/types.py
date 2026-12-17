"""Shared enums. Values are the English codes used in the DB and the API (04, 05).

Korean display labels live in packages/contracts/labels.ko.json; a test keeps the two in sync.
"""

from enum import StrEnum


class Verdict(StrEnum):
    """4-level verdict (docs/planning/02_DOMAIN_SPEC.md). `human_check` is a flag, not a verdict."""

    NORMAL = "normal"
    CAUTION = "caution"
    SUSPECTED_BREACH = "suspected_breach"
    UNDETERMINABLE = "undeterminable"


class Flag(StrEnum):
    HUMAN_CHECK = "human_check"
    PENDING_APPROVAL = "pending_approval"
    PROVISIONAL = "provisional"
    UNEXPLAINED = "unexplained"


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    WAITING_REVIEW = "waiting_review"
    WAITING_SUPPLEMENT = "waiting_supplement"
    WAITING_PUBLISH = "waiting_publish"
    PUBLISHED = "published"
    REJECTED = "rejected"
    FAILED = "failed"
    INVALIDATED = "invalidated"


class StepStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    SKIPPED = "skipped"
    WAITING = "waiting"


class RuleStatus(StrEnum):
    REUSED = "reused"
    PENDING_APPROVAL = "pending_approval"
    NEEDS_HUMAN = "needs_human"
    RUN_APPROVED = "run_approved"
    HUMAN_REVISED = "human_revised"
    REJECTED = "rejected"


class ApprovalScope(StrEnum):
    LONG_TERM = "long_term"


class DecisionAction(StrEnum):
    APPROVE = "approve"
    REVISE = "revise"
    REJECT = "reject"
    SUPPLEMENT = "supplement"
    REJECT_RUN = "reject_run"


class ResumeRoute(StrEnum):
    APPROVE = "approve"
    REVISE_RULES = "revise_rules"
    SUPPLEMENT = "supplement"
    REJECT_RUN = "reject_run"
    PUBLISH = "publish"


class DocumentRole(StrEnum):
    CONTRACT = "contract"
    LICENSE = "license"
    MODEL = "model"
    REGULATORY_MODEL = "regulatory_model"
    ACTUALS = "actuals"
    APPROVAL = "approval"
    NOTICE = "notice"
    SIGNED_TERMS = "signed_terms"
    REFERENCE = "reference"


class EvidenceKind(StrEnum):
    CLAUSE = "clause"
    DOCUMENT = "document"
    MODEL_CELL = "model_cell"
    ACTUAL_ROW = "actual_row"
    CALC = "calc"


class JobKind(StrEnum):
    RUN_START = "run.start"
    RUN_RESUME = "run.resume"
    DOCUMENT_INGEST = "document.ingest"
    CLAUSE_TRANSLATE = "clause.translate"


class Role(StrEnum):
    OPERATOR = "operator"
    REVIEWER = "reviewer"


class TranslationStatus(StrEnum):
    """clause_translations.status (04 §2.2, D-22)."""

    PENDING = "pending"
    DONE = "done"
    CHECK_FAILED = "check_failed"
    FAILED = "failed"


class IngestStatus(StrEnum):
    """document_versions.ingest_status. 04 names the column only; 05 §3 shows queued/done/failed."""

    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class ChecklistStatus(StrEnum):
    UNCHECKED = "unchecked"
    AGREED = "agreed"
    DISAGREED = "disagreed"


class ReviewRequestKind(StrEnum):
    RULE = "rule"
    MAPPING = "mapping"
    INTERPRETATION = "interpretation"
    VERSION_CONFLICT = "version_conflict"
    MISSING_TYPE = "missing_type"


class MappingStatus(StrEnum):
    PROPOSED = "proposed"
    APPROVED = "approved"
    RUN_APPROVED = "run_approved"


class ExclusionReason(StrEnum):
    NOT_VALID_ON_REFERENCE_DATE = "not_valid_on_reference_date"
    SUPERSEDED = "superseded"


class ClauseRefKind(StrEnum):
    DEFINITION = "definition"
    CROSS_REF = "cross_ref"


class HypothesisOutcome(StrEnum):
    SUPPORTED = "supported"
    REFUTED = "refuted"
    NO_EVIDENCE = "no_evidence"
    UNCERTAIN = "uncertain"


class AssetType(StrEnum):
    SUBSEA_INTERCONNECTOR = "subsea_interconnector"
    SOLAR = "solar"


class Strategy(StrEnum):
    GRID_INFRA = "grid_infra"
    RENEWABLES = "renewables"


class Country(StrEnum):
    """ISO 3166-1 alpha-2 codes of the countries the portfolio holds assets in."""

    GB = "GB"
    MX = "MX"


class Readiness(StrEnum):
    """Whether an asset has everything a check needs: rules and mappings approved."""

    PENDING = "pending"
    READY = "ready"


class CheckReason(StrEnum):
    QUARTER_CLOSE = "quarter_close"
    NEW_DILIGENCE = "new_diligence"
    DOCUMENT_REVISION = "document_revision"
    MODEL_CHANGE = "model_change"
    CORRECTION = "correction"


class ItemExclusionReason(StrEnum):
    """Why a rule produced no verdict in this run (wireframe v3 "적용 제외 · 미도래")."""

    NOT_YET_DUE = "not_yet_due"
    OUT_OF_PERIOD = "out_of_period"


class TodoKind(StrEnum):
    DECISION = "decision"
    PREP = "prep"


class TodoTask(StrEnum):
    FOLLOW_UP = "follow_up"
    FAILED_DOCUMENTS = "failed_documents"
    MAPPING_APPROVAL = "mapping_approval"
    RULE_EXTRACTION = "rule_extraction"
    RULE_APPROVAL = "rule_approval"


class HistoryKind(StrEnum):
    """Audit feed groups on the 분석 이력 screen (wireframe v3 KIND)."""

    DECISION = "decision"
    RULE = "rule"
    RUN = "run"
    DATA = "data"


class FollowUpStatus(StrEnum):
    """A follow-up action set at publish time (04 §2.6 follow_ups)."""

    OPEN = "open"
    DONE = "done"


class FollowUpSource(StrEnum):
    """Who set the follow-up: the reviewer by hand, or the cause analysis as proposed or edited."""

    MANUAL = "manual"
    CAUSE = "cause"
    CAUSE_EDITED = "cause_edited"


class ActualNature(StrEnum):
    """Where an actuals snapshot comes from: the operator's reports or public data."""

    ACTUAL = "actual"
    PUBLIC_DATA = "public_data"


class CheckCycle(StrEnum):
    """How often an asset is checked; annual follows the contract year."""

    QUARTERLY = "quarterly"
    SEMIANNUAL = "semiannual"
    ANNUAL = "annual"
