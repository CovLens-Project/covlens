import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from covlens.domain.judge import JudgeInput, judge
from covlens.domain.reason_codes import ReasonCode as R
from covlens.domain.types import Flag, RuleStatus, Verdict

CASES = Path(__file__).parents[1] / "fixtures/cases"
MARGIN = Decimal("0.05")  # D-23 values, test only
DEVIATION = Decimal("0.10")


def make(**kw: Any) -> JudgeInput:
    base: dict[str, Any] = {
        "evidence_ids": ["EV-1"],
        "missing_inputs": [],
        "has_formula": True,
        "has_criterion": True,
        "version_conflict": False,
        "definition_mismatch": False,
        "rule_status": RuleStatus.REUSED,
        "interpretation_unresolved": False,
        "compliance": "met",
        "margin_caution_ratio": MARGIN,
        "material_deviation_ratio": DEVIATION,
        "alert_policy_version": "ap-1",
        "as_of": date(2025, 12, 31),
    }
    base.update(kw)
    return JudgeInput(**base)


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((CASES / name).read_text(encoding="utf-8"))
    return data


# --- decision table rows ---


def test_row1_undeterminable_no_evidence() -> None:
    r = judge(make(evidence_ids=[]))
    assert r.verdict == Verdict.UNDETERMINABLE
    assert r.reason_codes == [R.NO_EVIDENCE]
    assert r.flags == []


def test_row1_collects_all_reasons_in_order() -> None:
    r = judge(
        make(
            evidence_ids=[],
            missing_inputs=["x"],
            has_formula=False,
            has_criterion=False,
            version_conflict=True,
            definition_mismatch=True,
        )
    )
    assert r.reason_codes == [
        R.NO_EVIDENCE,
        R.MISSING_INPUT,
        R.NO_FORMULA,
        R.NO_CRITERION,
        R.VERSION_CONFLICT,
        R.DEFINITION_MISMATCH,
    ]


def test_row2_needs_human_is_held() -> None:
    r = judge(make(rule_status=RuleStatus.NEEDS_HUMAN))
    assert r.verdict == Verdict.UNDETERMINABLE
    assert r.reason_codes == [R.INTERPRETATION_UNRESOLVED]
    assert r.flags == [Flag.HUMAN_CHECK]


def test_row2_interpretation_unresolved_is_held() -> None:
    r = judge(make(interpretation_unresolved=True))
    assert r.reason_codes == [R.INTERPRETATION_UNRESOLVED]
    assert Flag.HUMAN_CHECK in r.flags


def test_row3_suspected_breach() -> None:
    r = judge(make(compliance="not_met"))
    assert r.verdict == Verdict.SUSPECTED_BREACH
    assert r.reason_codes == [R.COMPLIANCE_NOT_MET]


def test_row4_caution_multiple_reasons_in_order() -> None:
    r = judge(
        make(
            margin_ratio=Decimal("0.01"),
            deviation_ratio=Decimal("-0.2"),
            consistency_mismatch=True,
            below_target=True,
        )
    )
    assert r.verdict == Verdict.CAUTION
    assert r.reason_codes == [
        R.MARGIN_BELOW_THRESHOLD,
        R.MATERIAL_DEVIATION,
        R.MODEL_MISMATCH,
        R.BELOW_TARGET,
    ]
    assert r.alert_policy_version == "ap-1"


def test_row5_normal() -> None:
    r = judge(make(margin_ratio=Decimal("0.5"), deviation_ratio=Decimal("0.01")))
    assert r.verdict == Verdict.NORMAL
    assert r.reason_codes == []
    assert r.flags == []


# --- row order ---


def test_undeterminable_beats_breach() -> None:
    r = judge(make(missing_inputs=["x"], compliance="not_met"))
    assert r.verdict == Verdict.UNDETERMINABLE
    assert r.reason_codes == [R.MISSING_INPUT]
    assert Flag.HUMAN_CHECK not in r.flags


def test_hold_beats_breach() -> None:
    r = judge(make(rule_status=RuleStatus.NEEDS_HUMAN, compliance="not_met"))
    assert r.reason_codes == [R.INTERPRETATION_UNRESOLVED]


def test_breach_beats_caution() -> None:
    r = judge(make(compliance="not_met", below_target=True))
    assert r.verdict == Verdict.SUSPECTED_BREACH
    assert r.reason_codes == [R.COMPLIANCE_NOT_MET]


def test_not_applicable_counts_as_met() -> None:
    assert judge(make(compliance="not_applicable")).verdict == Verdict.NORMAL
    r = judge(make(compliance="not_applicable", consistency_mismatch=True))
    assert r.verdict == Verdict.CAUTION


# --- thresholds ---


def test_margin_equal_to_threshold_is_caution() -> None:
    assert judge(make(margin_ratio=MARGIN)).reason_codes == [R.MARGIN_BELOW_THRESHOLD]
    assert judge(make(margin_ratio=Decimal("0.0501"))).verdict == Verdict.NORMAL


def test_deviation_equal_to_threshold_is_not_caution() -> None:
    assert judge(make(deviation_ratio=DEVIATION)).verdict == Verdict.NORMAL
    assert judge(make(deviation_ratio=-DEVIATION)).verdict == Verdict.NORMAL
    r = judge(make(deviation_ratio=Decimal("-0.1001")))
    assert r.reason_codes == [R.MATERIAL_DEVIATION]


def test_none_thresholds_are_ignored() -> None:
    r = judge(
        make(
            margin_ratio=Decimal("0"),
            deviation_ratio=Decimal("-9"),
            margin_caution_ratio=None,
            material_deviation_ratio=None,
        )
    )
    assert r.verdict == Verdict.NORMAL


# --- flags ---


def test_flags_attach_to_normal_and_caution() -> None:
    kw: dict[str, Any] = {
        "rule_status": RuleStatus.PENDING_APPROVAL,
        "period_end": date(2026, 3, 31),
        "uses_mock": True,
    }
    expected = sorted([Flag.PENDING_APPROVAL, Flag.PROVISIONAL, Flag.MOCK])
    normal = judge(make(**kw))
    assert normal.verdict == Verdict.NORMAL
    assert normal.flags == expected
    caution = judge(make(below_target=True, **kw))
    assert caution.verdict == Verdict.CAUTION
    assert caution.flags == expected


def test_provisional_only_before_period_end() -> None:
    assert Flag.PROVISIONAL not in judge(make(period_end=date(2025, 12, 31))).flags
    assert Flag.PROVISIONAL not in judge(make(period_end=None)).flags
    assert Flag.PROVISIONAL in judge(make(period_end=date(2026, 1, 1))).flags


def test_flags_on_breach_and_undeterminable() -> None:
    assert Flag.MOCK in judge(make(compliance="not_met", uses_mock=True)).flags
    assert Flag.MOCK in judge(make(evidence_ids=[], uses_mock=True)).flags


# --- CASE-2 ---


def case2_input(headroom: int) -> JudgeInput:
    c = load("case2_viking_availability.json")
    mpa = Decimal(c["licence_parameters"]["max_possible_availability_mwh"])
    dev = c["expected"]["three_way"]["deviation"]
    cons = c["expected"]["three_way"]["consistency"]
    return make(
        margin_ratio=Decimal(headroom) / mpa,
        deviation_ratio=Decimal(dev["gap_mwh"]) / Decimal(dev["model_mwh"]),
        consistency_mismatch=cons["model_assumption_pct"] != cons["licence_target_pct"],
        below_target=dev["best_case_actual_mwh"]
        < c["licence_parameters"]["availability_target_mwh"],
        as_of=date.fromisoformat(c["as_of"]),
        period_end=date.fromisoformat(c["relevant_year"]["end"]),
        uses_mock=True,
    )


def test_case2_caution_provisional() -> None:
    c = load("case2_viking_availability.json")
    r = judge(case2_input(c["expected"]["result_as_computed"]["headroom_to_MAT_mwh"]))
    assert r.verdict == Verdict.CAUTION
    assert r.reason_codes == [R.MODEL_MISMATCH, R.BELOW_TARGET]
    assert Flag.PROVISIONAL in r.flags


def test_case2_sensitivity_without_out02_approval_adds_margin_reason() -> None:
    c = load("case2_viking_availability.json")
    headroom = c["expected"]["sensitivities"]["if_OUT_02_approval_missing"]["headroom_to_MAT_mwh"]
    r = judge(case2_input(headroom))
    assert r.verdict == Verdict.CAUTION
    assert r.reason_codes == [R.MARGIN_BELOW_THRESHOLD, R.MODEL_MISMATCH, R.BELOW_TARGET]


# --- CASE-3 ---


def test_case3_late_cod_is_suspected_breach() -> None:
    c = load("case3_atsolar_cod.json")
    assert c["expected"]["delay_days"] == 152
    r = judge(make(compliance="not_met", as_of=date(2026, 12, 16)))
    assert r.verdict == Verdict.SUSPECTED_BREACH
    assert r.reason_codes == [R.COMPLIANCE_NOT_MET]
    # The cross-reference error is not an input of this item, so it does not block the verdict.
    assert Flag.HUMAN_CHECK not in r.flags
