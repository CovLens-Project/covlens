"""Energy minimum and spelled-out deadlines in compare_core (I-48 P4, P5)."""

import datetime as dt
from decimal import Decimal

from covlens.domain.formulas.vl import OutageInput
from covlens.domain.reason_codes import ReasonCode
from covlens.domain.types import Flag, RuleStatus, Verdict
from covlens.graph.compare_core import (
    AvailabilityFacts,
    CheckContext,
    CodFacts,
    RuleSpec,
    SubitemFacts,
    assess_availability,
    assess_cod,
    assess_subitem,
    group_rules,
)

CAPACITY, HOURS = Decimal(1400), Decimal(8766)  # CASE-2 licence parameters
OUTAGE_MWH = Decimal(12272400 - 10641400)  # leaves the CASE-2 actual of 10,641,400 MWh
CTX = CheckContext(
    as_of=dt.date(2026, 3, 1),
    period_end=dt.date(2026, 1, 31),
    margin_caution_ratio=Decimal("0.05"),
    material_deviation_ratio=Decimal("0.10"),
    alert_policy_version="mock-1",
)


def rule(rule_id: str, formula: str, threshold: str | None, unit: str, slot: str = "s") -> RuleSpec:
    return RuleSpec(
        rule_id=rule_id,
        slot_key=slot,
        formula_id=formula,
        threshold=threshold,
        unit=unit,
        status=RuleStatus.REUSED,
        evidence_ids=[f"EV-{rule_id}"],
    )


def facts(
    *, capacity: Decimal | None = CAPACITY, hours: Decimal | None = HOURS
) -> AvailabilityFacts:
    return AvailabilityFacts(
        rated_capacity_mw=capacity,
        hours_in_relevant_year=hours,
        outages=[OutageInput(outage_id="O1", outage_mwh=OUTAGE_MWH, deducted=False)],
    )


def availability(minimum: RuleSpec, facts_: AvailabilityFacts | None = None):  # type: ignore[no-untyped-def]
    target = rule(
        "T", "vl.target_gap", "10,800,000", "MWh", "t"
    )  # above the actual: below target, so caution
    groups = group_rules([minimum, target])
    assert len(groups) == 1
    return assess_availability(groups[0], facts_ or facts(), CTX)


def test_energy_minimum_gives_the_same_case2_numbers_as_a_ratio() -> None:
    by_ratio = availability(rule("R", "vl.margin_to_min", "80", "%"))
    by_energy = availability(rule("R", "vl.margin_to_min", "9,817,920", "MWh"))
    assert by_energy.compliance == by_ratio.compliance
    assert by_energy.compliance is not None
    assert by_energy.compliance["value"] == 86.71
    assert by_energy.compliance["threshold"] == 80.0
    assert by_energy.compliance["margin"] == {"value": 823480.0, "unit": "MWh"}
    margin = by_energy.calcs["margin"]
    assert margin.result["margin_mwh"] == Decimal(823480)
    assert margin.result["full_outage_hours"] == Decimal("588.2")
    assert by_energy.result.verdict == by_ratio.result.verdict == Verdict.CAUTION
    assert by_energy.result.reason_codes == by_ratio.result.reason_codes


def test_energy_conversion_is_recorded_with_the_mwh_value_and_unrounded_ratio() -> None:
    out = availability(rule("R", "vl.margin_to_min", "9,817,920", "mwh/year"))
    record = out.calcs["minimum_ratio"]
    assert record.full_name == "vl.minimum_ratio_from_mwh.v1"
    assert record.intermediates["minimum_mwh"] == Decimal(9817920)
    assert Decimal(record.inputs["max_possible_availability_mwh"]) == Decimal(12272400)
    assert record.result["minimum_ratio"] == Decimal("0.8")
    assert "minimum_ratio" not in availability(rule("R", "vl.margin_to_min", "80", "%")).calcs


def test_missing_capacity_or_hours_keeps_its_own_reason() -> None:
    minimum = rule("R", "vl.margin_to_min", "9,817,920", "MWh")
    for kwargs, reason in (
        ({"capacity": None}, "rated_capacity"),
        ({"hours": None}, "hours_in_relevant_year"),
    ):
        out = availability(minimum, facts(**kwargs))
        assert out.result.verdict == Verdict.UNDETERMINABLE
        assert reason in out.judge_input.missing_inputs
        assert "threshold:R" not in out.judge_input.missing_inputs


def test_unusable_energy_minimum_is_missing() -> None:
    for threshold, unit in (
        ("99,999,999", "MWh"),  # above the maximum possible: ratio over 1
        ("abc", "MWh"),
        (None, "MWh"),
        ("9,817,920", "GWh"),  # unknown unit: read as a ratio, out of range
    ):
        out = availability(rule("R", "vl.margin_to_min", threshold, unit))
        assert out.result.verdict == Verdict.UNDETERMINABLE
        assert "threshold:R" in out.judge_input.missing_inputs


def cod_group(termination: RuleSpec | None = None, limit: RuleSpec | None = None):  # type: ignore[no-untyped-def]
    delay = rule("D", "at.cod_delay_days", None, "", "cod")
    rules = [delay, *(r for r in (termination, limit) if r is not None)]
    return group_rules(rules)[0]


COD_FACTS = CodFacts(contract_cod=dt.date(2025, 6, 30), actual_cod=dt.date(2025, 9, 1))
COD_CTX = CheckContext(as_of=dt.date(2026, 1, 1), period_end=dt.date(2025, 12, 31))


def test_case3_termination_deadline_spelled_out_reads_as_12_months() -> None:
    spelled = cod_group(rule("X", "at.termination_right_date", "doce meses", "", "x"))
    digits = cod_group(rule("X", "at.termination_right_date", "12", "", "x"))
    out = assess_cod(spelled, COD_FACTS, COD_CTX)
    assert out.calcs["termination"].inputs["months_after_cod"] == 12
    assert (
        out.calcs["termination"].result
        == assess_cod(digits, COD_FACTS, COD_CTX).calcs["termination"].result
    )


def test_change_limit_in_years_words_and_bracketed_digits() -> None:
    group = cod_group(limit=rule("L", "at.cod_change_limit", "tres (3) años", "years", "l"))
    assert assess_cod(group, COD_FACTS, COD_CTX).calcs["change_limit"].inputs["max_years"] == 3


def test_deadline_that_cannot_be_read_or_has_the_wrong_unit_is_missing() -> None:
    for threshold, unit in (
        ("doce (11) meses", ""),
        ("doce y pico", ""),
        ("doce años", ""),  # years where months are expected
        ("12", "years"),  # rule unit disagrees with the slot
    ):
        group = cod_group(rule("X", "at.termination_right_date", threshold, unit, "x"))
        out = assess_cod(group, COD_FACTS, COD_CTX)
        assert out.result.verdict == Verdict.UNDETERMINABLE
        assert "threshold:X" in out.judge_input.missing_inputs


# --- D-56 (1): sub-items a person decides -----------------------------------------------------


def subitem(role: str, *, present: bool) -> SubitemFacts:
    return SubitemFacts(
        key="delay_cause", needs_role=role, present=present,
        evidence_ids=[f"doc:{role}"] if present else [],
    )  # fmt: skip


def test_subitem_without_its_document_is_missing_input() -> None:
    a = assess_subitem(
        subitem("notice", present=False), CTX, [rule("R", "at.cod_delay_days", None, "")]
    )
    assert a.result.verdict == Verdict.UNDETERMINABLE
    assert a.result.reason_codes == [ReasonCode.MISSING_INPUT]
    assert a.judge_input.missing_inputs == ["notice"]
    assert a.calcs == {}


def test_subitem_with_its_document_is_held_for_a_person() -> None:
    a = assess_subitem(
        subitem("notice", present=True), CTX, [rule("R", "at.cod_delay_days", None, "")]
    )
    assert a.result.verdict == Verdict.UNDETERMINABLE
    assert a.result.reason_codes == [ReasonCode.INTERPRETATION_UNRESOLVED]
    assert Flag.HUMAN_CHECK in a.result.flags


def test_subitem_does_not_change_the_cod_item() -> None:
    cod_rule = rule("R", "at.cod_delay_days", "2019-06-30", "")
    group = group_rules([cod_rule])[0]
    cod = CodFacts(contract_cod=dt.date(2019, 6, 30), actual_cod=dt.date(2019, 11, 29))
    before = assess_cod(group, cod, CTX)
    assess_subitem(subitem("notice", present=True), CTX, group.rules)
    after = assess_cod(group, cod, CTX)
    assert before == after
    assert before.result.verdict == Verdict.SUSPECTED_BREACH
