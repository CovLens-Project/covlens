"""The Python enums and the Korean label dictionary must list the same codes (05 §4)."""

import json
from enum import StrEnum
from pathlib import Path

import pytest

from covlens.domain import reason_codes, types

LABELS = json.loads(
    (Path(__file__).parents[3] / "packages/contracts/labels.ko.json").read_text(encoding="utf-8")
)

# UI-only sections: not backed by an enum, so they are excluded from the sync checks.
NON_ENUM_SECTIONS = {
    "nav",
    "history",
    "inbox",
    "report_list",
    "quarterly",
    "asset_form",
    "shell",
    "auth",
    "auth_error",
    "projects",
    "documents",
    "upload",
    "clause_view",
    "rules",
    "mappings",
    "mock_mode",
    "run_intake",
    "run_progress",
    "run_node",
    "findings",
    "finding_consistency",
    "review",
    "request_why",
    "dashboard",
    "draft_issue",  # a Literal, checked below
    "api_error",
    "invalid_decision_reason",
    "audit_event",
    "report_edit",
    "publication",
    "audit",
}

# Enums that appear in API payloads, and the labels.ko.json section for each.
# JobKind is queue-internal and never reaches the API.
API_ENUMS: dict[str, type[StrEnum]] = {
    "verdict": types.Verdict,
    "flag": types.Flag,
    "run_status": types.RunStatus,
    "step_status": types.StepStatus,
    "rule_status": types.RuleStatus,
    "approval_scope": types.ApprovalScope,
    "decision_action": types.DecisionAction,
    "resume_route": types.ResumeRoute,
    "document_role": types.DocumentRole,
    "evidence_kind": types.EvidenceKind,
    "role": types.Role,
    "translation_status": types.TranslationStatus,
    "ingest_status": types.IngestStatus,
    "checklist_status": types.ChecklistStatus,
    "review_request_kind": types.ReviewRequestKind,
    "mapping_status": types.MappingStatus,
    "exclusion_reason": types.ExclusionReason,
    "clause_ref_kind": types.ClauseRefKind,
    "hypothesis_outcome": types.HypothesisOutcome,
    "reason_code": reason_codes.ReasonCode,
    "asset_type": types.AssetType,
    "strategy": types.Strategy,
    "country": types.Country,
    "readiness": types.Readiness,
    "check_reason": types.CheckReason,
    "todo_kind": types.TodoKind,
    "todo_task": types.TodoTask,
    "actual_nature": types.ActualNature,
    "check_cycle": types.CheckCycle,
    "item_exclusion_reason": types.ItemExclusionReason,
    "follow_up_status": types.FollowUpStatus,
    "follow_up_source": types.FollowUpSource,
    "history_kind": types.HistoryKind,
}


@pytest.mark.parametrize(("section", "enum_cls"), list(API_ENUMS.items()))
def test_every_code_has_a_korean_label(section: str, enum_cls: type[StrEnum]) -> None:
    codes = {member.value for member in enum_cls}
    assert set(LABELS[section]) == codes
    assert all(label.strip() for label in LABELS[section].values())


def test_every_api_enum_is_registered() -> None:
    all_enums = {
        obj
        for module in (types, reason_codes)
        for obj in vars(module).values()
        if isinstance(obj, type) and issubclass(obj, StrEnum) and obj is not StrEnum
    }
    assert all_enums - set(API_ENUMS.values()) == {types.JobKind}
    assert set(LABELS) - NON_ENUM_SECTIONS == set(API_ENUMS)
    assert set(LABELS) >= NON_ENUM_SECTIONS


def test_draft_issue_labels_cover_every_problem_code() -> None:
    from typing import get_args

    from covlens.domain.draft_checks import DraftIssueCode

    assert set(LABELS["draft_issue"]) == set(get_args(DraftIssueCode))
