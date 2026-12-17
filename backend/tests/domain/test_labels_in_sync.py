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
    "metric",
    "llm_task",
    "doc_folder",
    "calc_input_unit",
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
    "clause_type",  # checked against clause_types.yaml below
    "slot_status",
    "slot_reason",
    "slot_name",  # checked against the project YAML slots below
    "unit",  # display names of English unit codes the API sends
    "formula_name",
    "calc_value",
    "market_indicator",
    "market_series",
    "market_provider",
    "api_status",  # screen text per HTTP status when the error code has no label
    "cause_status",  # FollowUp.cause_status is a free string, not an enum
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


def test_clause_type_labels_equal_the_yaml_names() -> None:
    import yaml

    raw = yaml.safe_load(
        (Path(__file__).parents[2] / "src/covlens/domain/clause_types.yaml").read_text("utf-8")
    )
    assert LABELS["clause_type"] == {t["key"]: t["name_ko"] for t in raw["types"]}


def test_slot_labels_cover_every_status_and_reason_resolve_rules_writes() -> None:
    from covlens.graph.nodes import resolve_rules as rr

    statuses = {m.value for m in types.RuleStatus} | {rr.HUMAN, rr.EXISTING, rr.MISSING, rr.FAILED}
    assert set(LABELS["slot_status"]) == statuses
    reasons = {
        rr.NO_EVIDENCE,
        rr.PREP_CLAUSES_FAILED,
        rr.LLM_FAILED,
        rr.CROSS_REFERENCE_MISMATCH,
        rr.REFERENCE_ONLY,
    }
    assert set(LABELS["slot_reason"]) == reasons
    # A status shared with rule_status must read the same on both screens.
    for code, text in LABELS["rule_status"].items():
        assert LABELS["slot_status"][code] == text


def _calc_names() -> tuple[set[str], set[str]]:
    """Every formula id, and every input and output name its screen record can show."""
    import datetime as dt
    from decimal import Decimal

    from covlens.domain.formulas import registry

    outage = {"outage_id": "O-1", "outage_mwh": Decimal(1), "deducted": False}
    base = {"actual_availability_mwh": Decimal(5), "max_possible_availability_mwh": Decimal(10)}
    day = dt.date(2030, 1, 1)
    samples: dict[str, dict[str, object]] = {
        "vl.availability": {
            "rated_capacity_mw": Decimal(1),
            "hours_in_relevant_year": Decimal(10),
            "outages": [outage],
        },
        "vl.margin_to_min": {**base, "minimum_ratio": Decimal("0.5"), "rated_capacity_mw": 1},
        "vl.minimum_ratio_from_mwh": {
            "minimum_mwh": Decimal(1),
            "max_possible_availability_mwh": Decimal(10),
        },
        "vl.target_gap": {**base, "target_ratio": Decimal("0.5")},
        "vl.model_deviation": {**base, "model_ratio": Decimal("0.5")},
        "vl.deviation_factors": {**base, "model_mwh": Decimal(4), "outages": [outage]},
        "at.cod_delay_days": {"contract_cod": day, "actual_cod": day},
        "at.termination_right_date": {"contract_cod": day, "months_after_cod": 12, "as_of": day},
        "at.cod_change_limit": {"contract_cod": day, "max_years": 3, "as_of": day},
    }
    # A new formula needs a sample here, so its names cannot slip past the label check.
    ids = {key[0] for key in registry._REGISTRY}
    assert ids == set(samples)
    from covlens.domain.formulas.vl import OutageInput

    names: set[str] = set(OutageInput.model_fields)
    for formula_id, inputs in samples.items():
        formula = registry.get(formula_id, 1)
        names |= set(formula.input_model.model_fields)
        names |= set(registry.calc(formula_id, 1, inputs).result)
    return ids, names


def test_formula_and_calc_value_labels_cover_the_registry() -> None:
    ids, names = _calc_names()
    assert set(LABELS["formula_name"]) == ids
    assert names <= set(LABELS["calc_value"])
    assert all(label.strip() for label in LABELS["formula_name"].values())
    assert all(label.strip() for label in LABELS["calc_value"].values())


def test_screen_formula_and_value_names_match_the_draft_names() -> None:
    # The draft (names_ko, packed with the backend image) and the screens (labels.ko.json) must
    # name a formula and a calc output the same way, or the report and the screen disagree.
    from covlens.domain.names_ko import FACT_NAMES, FORMULA_NAMES

    assert LABELS["formula_name"] == FORMULA_NAMES
    for key, (name, _meaning) in FACT_NAMES.items():
        formula, _, output = key.rpartition(".")
        if formula in FORMULA_NAMES:  # other keys (consistency.*, …) are not calc outputs
            assert LABELS["calc_value"].get(output) == name, key


def test_slot_names_cover_every_configured_slot_key() -> None:
    from covlens.domain.config import load_project

    keys = {s.slot_key for code in ("at", "vl") for s in load_project(code).slots}
    assert keys <= set(LABELS["slot_name"])
    assert all(label.strip() for label in LABELS["slot_name"].values())
