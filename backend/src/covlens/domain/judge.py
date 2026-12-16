"""Verdict decision table as a pure function (02 MVP verdict policy, D-06, D-23, 03 §4.6)."""

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

from covlens.domain.reason_codes import ReasonCode
from covlens.domain.types import Flag, RuleStatus, Verdict


class JudgeInput(BaseModel):
    """One check item. Thresholds come in as input so no alert policy value lives in code.

    Rule-check notes that no verdict leans on (e.g. the CASE-3 cross-reference error) are not
    judged here. The caller (D-05) passes such an item with `interpretation_unresolved=False`.
    """

    model_config = ConfigDict(frozen=True)

    evidence_ids: list[str]
    missing_inputs: list[str]
    has_formula: bool  # date comparisons need no formula: pass True
    has_criterion: bool
    version_conflict: bool
    definition_mismatch: bool
    rule_status: RuleStatus
    interpretation_unresolved: bool  # interpretations differ, or a cross-ref this item relies on
    compliance: Literal["met", "not_met", "not_applicable"]
    margin_ratio: Decimal | None = None  # headroom / MPA
    deviation_ratio: Decimal | None = None  # gap / model value, signed
    consistency_mismatch: bool = False
    below_target: bool = False
    margin_caution_ratio: Decimal | None = None
    material_deviation_ratio: Decimal | None = None
    alert_policy_version: str | None = None
    as_of: date
    period_end: date | None = None
    uses_mock: bool = False


class JudgeResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    verdict: Verdict
    reason_codes: list[ReasonCode]
    flags: list[Flag]
    alert_policy_version: str | None = None


def _undeterminable_reasons(inp: JudgeInput) -> list[ReasonCode]:
    checks = (
        (not inp.evidence_ids, ReasonCode.NO_EVIDENCE),
        (bool(inp.missing_inputs), ReasonCode.MISSING_INPUT),
        (not inp.has_formula, ReasonCode.NO_FORMULA),
        (not inp.has_criterion, ReasonCode.NO_CRITERION),
        (inp.version_conflict, ReasonCode.VERSION_CONFLICT),
        (inp.definition_mismatch, ReasonCode.DEFINITION_MISMATCH),
    )
    return [code for hit, code in checks if hit]


def _caution_reasons(inp: JudgeInput) -> list[ReasonCode]:
    reasons: list[ReasonCode] = []
    if (
        inp.margin_ratio is not None
        and inp.margin_caution_ratio is not None
        and inp.margin_ratio <= inp.margin_caution_ratio
    ):
        reasons.append(ReasonCode.MARGIN_BELOW_THRESHOLD)
    if (
        inp.deviation_ratio is not None
        and inp.material_deviation_ratio is not None
        and abs(inp.deviation_ratio) > inp.material_deviation_ratio
    ):
        reasons.append(ReasonCode.MATERIAL_DEVIATION)
    if inp.consistency_mismatch:
        reasons.append(ReasonCode.MODEL_MISMATCH)
    if inp.below_target:
        reasons.append(ReasonCode.BELOW_TARGET)
    return reasons


def _flags(inp: JudgeInput, *, held: bool) -> list[Flag]:
    flags: set[Flag] = set()
    if inp.rule_status == RuleStatus.PENDING_APPROVAL:
        flags.add(Flag.PENDING_APPROVAL)
    if inp.period_end is not None and inp.as_of < inp.period_end:
        flags.add(Flag.PROVISIONAL)
    if inp.uses_mock:
        flags.add(Flag.MOCK)
    if held:
        flags.add(Flag.HUMAN_CHECK)
    return sorted(flags)


def judge(inp: JudgeInput) -> JudgeResult:
    """Apply the decision table top-down; the first matching row wins."""
    reasons = _undeterminable_reasons(inp)
    verdict: Verdict
    held = False
    if reasons:
        verdict = Verdict.UNDETERMINABLE
    elif inp.rule_status == RuleStatus.NEEDS_HUMAN or inp.interpretation_unresolved:
        verdict = Verdict.UNDETERMINABLE
        reasons = [ReasonCode.INTERPRETATION_UNRESOLVED]
        held = True
    elif inp.compliance == "not_met":
        verdict = Verdict.SUSPECTED_BREACH
        reasons = [ReasonCode.COMPLIANCE_NOT_MET]
    else:
        # "not_applicable" counts as met (02)
        reasons = _caution_reasons(inp)
        verdict = Verdict.CAUTION if reasons else Verdict.NORMAL
    return JudgeResult(
        verdict=verdict,
        reason_codes=reasons,
        flags=_flags(inp, held=held),
        alert_policy_version=inp.alert_policy_version,
    )
