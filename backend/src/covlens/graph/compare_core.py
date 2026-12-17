"""Pure assembly of one check item: rules and facts -> `calc` -> `judge` (03 §4.6, D-05).

No DB, clock or file access. The `compare` node reads rows and fills the fact objects; the
golden harness fills the same objects from CASE JSON, so the golden tests run this code.
Every number comes from `calc` and every verdict from `judge` (rule 1); this module only
decides which formula gets which input and how a missing input turns into MISSING_INPUT.
"""

import re
from collections.abc import Iterable
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from covlens.domain.formulas import CalcResult, calc, is_registered
from covlens.domain.formulas.registry import round_display
from covlens.domain.formulas.vl import OutageInput
from covlens.domain.judge import JudgeInput, JudgeResult, judge
from covlens.domain.number_words import PeriodUnit, parse_whole_number, period_unit
from covlens.domain.periods import parse_period_key
from covlens.domain.reason_codes import ReasonCode
from covlens.domain.types import Flag, ItemExclusionReason, RuleStatus, Verdict

AVAILABILITY = "vl.margin_to_min"
TARGET_GAP = "vl.target_gap"
MODEL_DEVIATION = "vl.model_deviation"
COD_DELAY = "at.cod_delay_days"
TERMINATION = "at.termination_right_date"
CHANGE_LIMIT = "at.cod_change_limit"

# Which formulas make one check item. The first is the item's own rule; the others are
# companions that add a sub-check (target, model assumption, deadlines) to the same finding.
FAMILIES: dict[str, tuple[str, ...]] = {
    AVAILABILITY: (TARGET_GAP, MODEL_DEVIATION),
    COD_DELAY: (TERMINATION, CHANGE_LIMIT),
}
_COMPANION_OF = {c: primary for primary, companions in FAMILIES.items() for c in companions}

_VERSION_SUFFIX = re.compile(r"^(?P<base>.+)\.v(?P<version>\d+)$")
_PERCENT_UNITS = {"%", "pct", "percent"}
_ENERGY_UNITS = {"mwh", "mwh/year", "mwh/yr", "mwh/a", "mwh per year"}
MIN_RATIO_FROM_MWH = "vl.minimum_ratio_from_mwh"
_ONE_HUNDRED = Decimal(100)

# Weakest status first: the item takes the most blocking status among the rules it relies on.
_STATUS_ORDER = (
    RuleStatus.REJECTED,
    RuleStatus.NEEDS_HUMAN,
    RuleStatus.PENDING_APPROVAL,
    RuleStatus.RUN_APPROVED,
    RuleStatus.HUMAN_REVISED,
    RuleStatus.REUSED,
)

# The API contract wants one number per calc record; this is the key that stands for it.
PRIMARY_RESULT: dict[str, str] = {
    "vl.availability": "availability_pct",
    "vl.margin_to_min": "margin_mwh",
    MIN_RATIO_FROM_MWH: "minimum_ratio",
    "vl.target_gap": "gap_mwh",
    "vl.model_deviation": "deviation_mwh",
    "vl.deviation_factors": "residual_mwh",
    "at.cod_delay_days": "delay_days",
    "at.termination_right_date": "reached",
    "at.cod_change_limit": "within_limit",
}


class RuleSpec(BaseModel):
    """What compare needs of a rule version (a DB row or a golden fixture)."""

    model_config = ConfigDict(frozen=True)

    rule_id: str
    slot_key: str
    metric: str = ""
    formula_id: str | None = None
    threshold: str | None = None
    unit: str = ""
    period: str | None = None
    status: RuleStatus
    evidence_ids: list[str] = []
    # False for a rule-check note (e.g. a cross-reference error) that no verdict leans on.
    affects_verdict: bool = True

    @property
    def formula(self) -> tuple[str, int] | None:
        """(id, version) of the formula when compare can assemble its inputs."""
        if not self.formula_id:
            return None
        match = _VERSION_SUFFIX.match(self.formula_id)
        base, version = (match["base"], int(match["version"])) if match else (self.formula_id, 1)
        known = base in FAMILIES or base in _COMPANION_OF
        return (base, version) if known and is_registered(base, version) else None


class CheckContext(BaseModel):
    """The clock and the alert policy of one run (thresholds are inputs, D-23)."""

    model_config = ConfigDict(frozen=True)

    as_of: date
    period_end: date | None
    margin_caution_ratio: Decimal | None = None
    material_deviation_ratio: Decimal | None = None
    alert_policy_version: str | None = None


class RuleGroup(BaseModel):
    """The rules of one check item. `primary` is None when only companions exist."""

    model_config = ConfigDict(frozen=True)

    family: str  # the primary formula id, or "" for a rule compare cannot assemble
    primary: RuleSpec | None
    companions: list[RuleSpec] = []

    @property
    def rules(self) -> list[RuleSpec]:
        return ([self.primary] if self.primary else []) + self.companions

    @property
    def lead(self) -> RuleSpec:
        """The rule a finding points at."""
        return self.rules[0]


class Assessment(BaseModel):
    """What `compare` persists for one check item."""

    judge_input: JudgeInput
    result: JudgeResult
    calcs: dict[str, CalcResult] = {}
    notes: list[str] = []  # rule ids that need a human but do not block the verdict
    consistency: dict[str, Any] | None = None
    compliance: dict[str, Any] | None = None
    deviation: dict[str, Any] | None = None
    model_value_used: Decimal | None = None


class AvailabilityFacts(BaseModel):
    model_config = ConfigDict(frozen=True)

    rated_capacity_mw: Decimal | None
    hours_in_relevant_year: Decimal | None  # licence value (8766), never derived from dates
    outages: list[OutageInput]
    model_ratio: Decimal | None = None  # the mapped model assumption, as a ratio
    model_pending: bool = False  # the mapping behind it is proposed, not approved (D-43 (1))
    missing_inputs: list[str] = []


class CodFacts(BaseModel):
    model_config = ConfigDict(frozen=True)

    contract_cod: date | None
    actual_cod: date | None
    missing_inputs: list[str] = []


class OutageFacts(BaseModel):
    model_config = ConfigDict(frozen=True)

    outage_id: str
    claims_exclusion: bool  # the operator asks for it to be left out of the outage total
    has_approval: bool  # an approval document is paired with the outage (03 §4.4)


class SubitemFacts(BaseModel):
    model_config = ConfigDict(frozen=True)

    key: str
    needs_role: str
    present: bool  # a document of that role is in this run's inputs
    evidence_ids: list[str] = []


class OutageTreatment(BaseModel):
    judge_input: JudgeInput
    result: JudgeResult
    deducted: bool


# --- grouping --------------------------------------------------------------------------------


def aggregate_status(rules: Iterable[RuleSpec]) -> RuleStatus:
    statuses = {r.status for r in rules if r.affects_verdict}
    return next((s for s in _STATUS_ORDER if s in statuses), RuleStatus.REUSED)


def group_rules(rules: Iterable[RuleSpec]) -> list[RuleGroup]:
    """One group per check item: a primary with its companions, or a rule on its own."""
    ordered = list(rules)
    groups: list[RuleGroup] = []
    for family in FAMILIES:
        primaries = [r for r in ordered if r.formula and r.formula[0] == family]
        companions = [r for r in ordered if r.formula and _COMPANION_OF.get(r.formula[0]) == family]
        if not primaries and not companions:
            continue
        # A second rule with the same formula stays on its own: two readings of one item
        # are not merged silently.
        groups.append(
            RuleGroup(
                family=family,
                primary=primaries[0] if primaries else None,
                companions=companions + primaries[1:],
            )
        )
    grouped = {r.rule_id for g in groups for r in g.rules}
    groups.extend(RuleGroup(family="", primary=r) for r in ordered if r.rule_id not in grouped)
    return groups


def exclusion_for(
    rule: RuleSpec, run_start: date, run_end: date
) -> tuple[ItemExclusionReason, date] | None:
    """Why a rule is left out of this run: its period lies after or before the run's.

    Only a period written as a calendar key (`2026 Q1`, `2026 H2`, `start/end`) can be placed;
    anything else ("annual") applies to every run.
    """
    period = parse_period_key(rule.period) if rule.period else None
    if period is None:
        return None
    if period.start > run_end:
        return ItemExclusionReason.NOT_YET_DUE, period.start
    if period.end < run_start:
        return ItemExclusionReason.OUT_OF_PERIOD, period.start
    return None


# --- shared assembly -------------------------------------------------------------------------


def _judge_input(
    rules: list[RuleSpec],
    ctx: CheckContext,
    *,
    missing_inputs: list[str] | None = None,
    has_formula: bool | None = None,
    evidence_ids: list[str] | None = None,
    has_criterion: bool | None = None,
    interpretation_unresolved: bool = False,
    compliance: Literal["met", "not_met", "not_applicable"] = "not_applicable",
    **measures: Any,
) -> JudgeInput:
    relied_on = [r for r in rules if r.affects_verdict]
    return JudgeInput(
        evidence_ids=evidence_ids
        if evidence_ids is not None
        else [e for r in relied_on for e in r.evidence_ids],
        missing_inputs=missing_inputs or [],
        has_formula=all(r.formula is not None for r in relied_on)
        if has_formula is None
        else has_formula,
        has_criterion=bool(relied_on) if has_criterion is None else has_criterion,
        version_conflict=False,
        definition_mismatch=False,
        rule_status=aggregate_status(rules),
        interpretation_unresolved=interpretation_unresolved,
        compliance=compliance,
        margin_caution_ratio=ctx.margin_caution_ratio,
        material_deviation_ratio=ctx.material_deviation_ratio,
        alert_policy_version=ctx.alert_policy_version,
        as_of=ctx.as_of,
        period_end=ctx.period_end,
        **measures,
    )


def _held(rules: list[RuleSpec], ctx: CheckContext, missing: list[str]) -> Assessment:
    """No calculation: inputs are missing, or a person has to settle the rule first."""
    judge_input = _judge_input(rules, ctx, missing_inputs=missing)
    return Assessment(judge_input=judge_input, result=judge(judge_input))


def assess_rejected(rules: list[RuleSpec], ctx: CheckContext) -> Assessment:
    """A person rejected a rule this item relies on (07 D-07): no calculation, the item is
    undeterminable for that reason. The rule's own formula may be only a companion's, so the
    whole group is held, not just its lead."""
    judge_input = _judge_input(rules, ctx)
    result = judge(judge_input).model_copy(
        update={
            "verdict": Verdict.UNDETERMINABLE,
            "reason_codes": [ReasonCode.RULE_REJECTED],
            "flags": [],
        }
    )
    return Assessment(judge_input=judge_input, result=result)


def assess_unevaluable(
    rules: list[RuleSpec], ctx: CheckContext, *, missing_inputs: list[str]
) -> Assessment:
    """An item whose inputs are missing: no calc runs, judge returns undeterminable."""
    return _held(rules, ctx, missing_inputs)


def assess_missing_slot(ctx: CheckContext) -> Assessment:
    """A slot with no rule (coverage report): nothing to compare against."""
    judge_input = _judge_input([], ctx, has_formula=True)
    return Assessment(judge_input=judge_input, result=judge(judge_input))


def assess_sibling_xref(evidence_ids: list[str], ctx: CheckContext) -> Assessment:
    """A clause next to a basis clause cites a clause that its peers do not (D-56 (2)). The
    code does not say which reference is right: the item is held for a person (judge turns
    the unresolved reading into undeterminable + human check) and no verdict item changes.
    The written and suggested references travel with the clause evidence."""
    judge_input = _judge_input(
        [],
        ctx,
        has_formula=True,
        has_criterion=True,
        evidence_ids=evidence_ids,
        interpretation_unresolved=True,
    )
    return Assessment(judge_input=judge_input, result=judge(judge_input))


def assess_unusable(rule: RuleSpec, ctx: CheckContext) -> Assessment:
    """A rule whose formula is empty or unknown: no calculation, a person must fix the rule."""
    judge_input = _judge_input([rule], ctx)
    result = judge(judge_input)
    flags = sorted({*result.flags, Flag.HUMAN_CHECK})
    return Assessment(judge_input=judge_input, result=result.model_copy(update={"flags": flags}))


def _decimal(value: str | None) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(value.strip().replace(",", ""))
    except InvalidOperation:
        return None


def _is_energy(rule: RuleSpec) -> bool:
    return rule.unit.strip().lower() in _ENERGY_UNITS


def _ratio(rule: RuleSpec) -> Decimal | None:
    value = _decimal(rule.threshold)
    if value is None:
        return None
    if rule.unit.strip().lower() in _PERCENT_UNITS:
        value /= _ONE_HUNDRED
    return value if 0 <= value <= 1 else None


def _need[T](value: T | None) -> T:
    """Narrow a value the held-check above already proved present."""
    if value is None:
        raise ValueError("input missing after the missing-input check")
    return value


def _num(result: CalcResult, key: str, intermediate: bool = False) -> Decimal:
    value = (result.intermediates if intermediate else result.result)[key]
    if not isinstance(value, Decimal):
        raise TypeError(f"{result.full_name}: {key} is not a number")
    return value


def _flag(result: CalcResult, key: str) -> bool:
    value = result.result[key]
    if not isinstance(value, bool):
        raise TypeError(f"{result.full_name}: {key} is not a flag")
    return value


def _find(group: RuleGroup, formula: str) -> RuleSpec | None:
    return next((r for r in group.rules if r.formula and r.formula[0] == formula), None)


def _version(rule: RuleSpec) -> int:
    return _need(rule.formula)[1]


def _held_or_none(group: RuleGroup, ctx: CheckContext, missing: list[str]) -> Assessment | None:
    if missing or group.primary is None or aggregate_status(group.rules) == RuleStatus.NEEDS_HUMAN:
        return _held(group.rules, ctx, missing)
    return None


# --- availability (Viking Link) --------------------------------------------------------------


def assess_availability(
    group: RuleGroup, facts: AvailabilityFacts, ctx: CheckContext
) -> Assessment:
    min_rule, target_rule = group.primary, _find(group, TARGET_GAP)
    model_rule = _find(group, MODEL_DEVIATION)
    missing = list(facts.missing_inputs)
    if facts.rated_capacity_mw is None:
        missing.append("rated_capacity")
    if facts.hours_in_relevant_year is None:
        missing.append("hours_in_relevant_year")
    if model_rule is not None and facts.model_ratio is None and "fin_model" not in missing:
        missing.append("fin_model")
    # An energy minimum is turned into a ratio by calc below; the capacity and hours it needs
    # are reported above, so only a usable figure is checked here.
    minimum_mwh: Decimal | None = None
    minimum: Decimal | None = None
    if min_rule is not None:
        if _is_energy(min_rule):
            minimum_mwh = _decimal(min_rule.threshold)
            capacity_hours = (facts.rated_capacity_mw, facts.hours_in_relevant_year)
            if minimum_mwh is not None and None not in capacity_hours:
                ceiling = _need(capacity_hours[0]) * _need(capacity_hours[1])
                if ceiling <= 0 or not 0 <= minimum_mwh / ceiling <= 1:
                    minimum_mwh = None
            if minimum_mwh is None:
                missing.append(f"threshold:{min_rule.rule_id}")
        else:
            minimum = _ratio(min_rule)
            if minimum is None:
                missing.append(f"threshold:{min_rule.rule_id}")
    target_mwh, target_ratio = None, None
    if target_rule is not None:
        if _is_energy(target_rule):
            target_mwh = _decimal(target_rule.threshold)
        else:
            target_ratio = _ratio(target_rule)
        if target_mwh is None and target_ratio is None:
            missing.append(f"threshold:{target_rule.rule_id}")
    held = _held_or_none(group, ctx, missing)
    if held is not None:
        return held
    min_rule = _need(min_rule)
    capacity = _need(facts.rated_capacity_mw)
    hours = _need(facts.hours_in_relevant_year)

    availability = calc(
        "vl.availability",
        1,
        {
            "rated_capacity_mw": capacity,
            "hours_in_relevant_year": hours,
            "outages": [o.model_dump() for o in facts.outages],
        },
    )
    actual = _num(availability, "actual_availability_mwh")
    mpa = _num(availability, "max_possible_availability_mwh", intermediate=True)
    calcs: dict[str, CalcResult] = {"availability": availability}
    if minimum_mwh is not None:
        # The record keeps the MWh figure and the division, so the report shows where the
        # ratio came from (I-48 P4).
        conversion = calc(
            MIN_RATIO_FROM_MWH,
            1,
            {"minimum_mwh": minimum_mwh, "max_possible_availability_mwh": mpa},
        )
        calcs["minimum_ratio"] = conversion
        minimum = _num(conversion, "minimum_ratio")
    minimum = _need(minimum)
    margin = calc(
        AVAILABILITY,
        _version(min_rule),
        {
            "actual_availability_mwh": actual,
            "max_possible_availability_mwh": mpa,
            "minimum_ratio": minimum,
            "rated_capacity_mw": capacity,
        },
    )
    margin_mwh = _num(margin, "margin_mwh")
    calcs["margin"] = margin
    measures: dict[str, Any] = {"margin_ratio": margin_mwh / mpa}

    if target_rule is not None:
        gap = calc(
            TARGET_GAP,
            _version(target_rule),
            {
                "actual_availability_mwh": actual,
                "max_possible_availability_mwh": mpa,
                "target_mwh": target_mwh,
                "target_ratio": target_ratio,
            },
        )
        calcs["target_gap"] = gap
        measures["below_target"] = _flag(gap, "below_target")
    consistency = deviation_view = None
    model_used = None
    if model_rule is not None:
        model_ratio = _need(facts.model_ratio)
        deviation = calc(
            MODEL_DEVIATION,
            _version(model_rule),
            {
                "actual_availability_mwh": actual,
                "max_possible_availability_mwh": mpa,
                "model_ratio": model_ratio,
            },
        )
        calcs["model_deviation"] = deviation
        deviation_mwh = _num(deviation, "deviation_mwh")
        model_mwh = _num(deviation, "model_mwh")
        measures["deviation_ratio"] = deviation_mwh / model_mwh
        model_used = model_ratio
        if target_rule is not None:
            # The model assumption is a mismatch when it differs from the licence target
            # (01 §6 CASE-2). The target percentage comes from the target gap's own input.
            target_value = _num(calcs["target_gap"], "target_mwh", intermediate=True)
            target_pct = round_display(target_value / mpa * _ONE_HUNDRED)
            model_pct = round_display(model_ratio * _ONE_HUNDRED)
            measures["consistency_mismatch"] = model_pct != target_pct
            consistency = {
                "result": "mismatch" if model_pct != target_pct else "match",
                "model_value": float(model_pct),
                "contract_value": float(target_pct),
            }
        material = ctx.material_deviation_ratio
        deviation_view = {
            "value": float(deviation_mwh),
            "unit": "MWh",
            "material": material is not None and abs(measures["deviation_ratio"]) > material,
        }

    # "met" is the minimum availability (e.g. 80%); its headroom is already in margin_ratio.
    compliance: Literal["met", "not_met"] = "met" if margin_mwh >= 0 else "not_met"
    judge_input = _judge_input(group.rules, ctx, compliance=compliance, **measures)
    result = judge(judge_input)
    if model_used is not None and facts.model_pending:
        # Same principle as a pending rule: judge on the proposal and flag it (D-43 (1)).
        flags = sorted({*result.flags, Flag.PENDING_APPROVAL})
        result = result.model_copy(update={"flags": flags})
    return Assessment(
        judge_input=judge_input,
        result=result,
        calcs=calcs,
        consistency=consistency,
        compliance={
            "value": float(_num(availability, "availability_pct")),
            "threshold": float(round_display(minimum * _ONE_HUNDRED)),
            "margin": {"value": float(margin_mwh), "unit": "MWh"},
        },
        deviation=deviation_view,
        model_value_used=model_used,
    )


# --- COD (AT Solar) --------------------------------------------------------------------------


def _whole(rule: RuleSpec, expected: PeriodUnit) -> int | None:
    """The threshold as a whole number of `expected` units; digits or a spelled-out number."""
    parsed = parse_whole_number(rule.threshold)
    if parsed is None:
        return None
    for unit in (parsed.unit, period_unit(rule.unit)):
        if unit is not None and unit != expected:
            return None
    return parsed.value


def assess_cod(group: RuleGroup, facts: CodFacts, ctx: CheckContext) -> Assessment:
    delay_rule = group.primary
    term_rule, limit_rule = _find(group, TERMINATION), _find(group, CHANGE_LIMIT)
    missing = list(facts.missing_inputs)
    months = _whole(term_rule, PeriodUnit.MONTH) if term_rule else None
    years = _whole(limit_rule, PeriodUnit.YEAR) if limit_rule else None
    for rule, value in ((term_rule, months), (limit_rule, years)):
        if rule is not None and value is None:
            missing.append(f"threshold:{rule.rule_id}")
    if facts.contract_cod is None:
        missing.append("contract_cod")
    if facts.actual_cod is None:
        missing.append("actual_cod")
    held = _held_or_none(group, ctx, missing)
    if held is not None:
        return held
    delay_rule = _need(delay_rule)
    contract_cod, actual_cod = _need(facts.contract_cod), _need(facts.actual_cod)

    delay = calc(
        COD_DELAY,
        _version(delay_rule),
        {"contract_cod": contract_cod, "actual_cod": actual_cod},
    )
    calcs = {"delay": delay}
    if term_rule is not None and months is not None:
        calcs["termination"] = calc(
            TERMINATION,
            _version(term_rule),
            {"contract_cod": contract_cod, "months_after_cod": months, "as_of": ctx.as_of},
        )
    if limit_rule is not None and years is not None:
        calcs["change_limit"] = calc(
            CHANGE_LIMIT,
            _version(limit_rule),
            {
                "contract_cod": contract_cod,
                "max_years": years,
                "as_of": actual_cod,
            },
        )
    late = _flag(delay, "late")
    delay_days = _num(delay, "delay_days")
    compliance: Literal["met", "not_met"] = "not_met" if late else "met"
    judge_input = _judge_input(group.rules, ctx, compliance=compliance)
    return Assessment(
        judge_input=judge_input,
        result=judge(judge_input),
        calcs=calcs,
        compliance={
            "value": float(delay_days),
            "threshold": 0.0,
            "margin": {"value": float(-delay_days), "unit": "days"},
        },
    )


# --- outage treatment (03 §4.4, B-07) --------------------------------------------------------


def assess_outage(outage: OutageFacts, ctx: CheckContext, rules: list[RuleSpec]) -> OutageTreatment:
    """Whether one outage is deducted from the outage total, and whether a person must look.

    Only an outage with a paired approval document is deducted (is_deductible). An outage the
    operator wants excluded without one (a notice only) stays in the total, and whether its
    reason (e.g. Exceptional Event) holds is an Authority decision that nothing here can
    make: the sub-item is held for a person.
    """
    deducted = outage.has_approval
    needs_person = outage.claims_exclusion and not outage.has_approval
    judge_input = _judge_input(
        rules,
        ctx,
        interpretation_unresolved=needs_person,
        has_formula=True,
        has_criterion=True,  # the criterion is the approval-document rule itself (03 §4.4)
        evidence_ids=[f"outage:{outage.outage_id}"],
    )
    return OutageTreatment(judge_input=judge_input, result=judge(judge_input), deducted=deducted)


# --- sub-items a person decides (D-56 (1)) ----------------------------------------------------


def assess_subitem(facts: SubitemFacts, ctx: CheckContext, rules: list[RuleSpec]) -> Assessment:
    """A sub-item whose answer (does the delay reason exempt, is the signed contract the model
    contract) is a person's call. Without the needed document it is missing input; with it, held
    for a person. The check item's own verdict is not touched."""
    judge_input = _judge_input(
        rules,
        ctx,
        missing_inputs=[] if facts.present else [facts.needs_role],
        interpretation_unresolved=facts.present,
        has_formula=True,
        has_criterion=True,
        evidence_ids=facts.evidence_ids if facts.present else None,
    )
    return Assessment(judge_input=judge_input, result=judge(judge_input))


# --- routing ---------------------------------------------------------------------------------


def wants_explanation(assessments: Iterable[Assessment]) -> bool:
    """03 §2 / 04 05: a breach, an item that needs a person, or a caution with a gap."""
    for a in assessments:
        if a.result.verdict == Verdict.SUSPECTED_BREACH or Flag.HUMAN_CHECK in a.result.flags:
            return True
        if a.result.verdict == Verdict.CAUTION and (
            a.deviation is not None or ReasonCode.MATERIAL_DEVIATION in a.result.reason_codes
        ):
            return True
    return False
