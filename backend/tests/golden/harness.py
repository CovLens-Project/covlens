"""Golden harness: approved-rule fixture + mock CASE input -> calc -> JudgeInput -> judge().

A shrunken `compare` node (03 §4.6, D-05). The step functions (`load_rules`, `run_availability`,
`run_cod`, `run_unevaluable`) are shaped so D-05 can take them over: rules and inputs go in,
calc records and a JudgeResult come out. Nothing here talks to a DB, LLM or file besides fixtures.
Alert thresholds are read from the project config (D-23), never written in tests.
"""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path, PurePath
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict

from covlens.domain.config import load_project
from covlens.domain.formulas import CalcResult, calc
from covlens.domain.formulas.registry import round_display
from covlens.domain.judge import JudgeInput, JudgeResult, judge
from covlens.domain.types import RuleStatus
from covlens.domain.versions import VersionCandidate
from covlens.ingest.clauses import ClauseDraft, hash_clause_text

FIXTURES = Path(__file__).parents[1] / "fixtures"

# Weakest status first: the item takes the most blocking status among the rules it relies on.
_STATUS_ORDER = (
    RuleStatus.NEEDS_HUMAN,
    RuleStatus.PENDING_APPROVAL,
    RuleStatus.RUN_APPROVED,
    RuleStatus.HUMAN_REVISED,
    RuleStatus.REUSED,
)


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    rule_id: str
    slot_key: str
    evidence_ids: list[str]
    metric: str
    comparison: str
    threshold: str | None
    params: dict[str, str] = {}
    formula_id: str | None
    formula_version: int | None
    status: RuleStatus
    mock: bool
    affects_verdict: bool = True


class RuleSet(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    case_id: str
    project: str
    rules: list[Rule]

    def by_comparison(self, comparison: str) -> Rule:
        matches = [r for r in self.rules if r.comparison == comparison]
        if len(matches) != 1:
            raise LookupError(
                f"{self.case_id}: expected one {comparison!r} rule, got {len(matches)}"
            )
        return matches[0]

    def find(self, comparison: str) -> Rule | None:
        return next((r for r in self.rules if r.comparison == comparison), None)


class ItemOutcome(BaseModel):
    """What `compare` would persist for one check item: calc records plus the verdict."""

    judge_input: JudgeInput
    result: JudgeResult
    calcs: dict[str, CalcResult] = {}
    notes: list[str] = []  # rule ids that need a human but do not block the verdict


def load_case(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / "cases" / name).read_text(encoding="utf-8"))
    return data


def load_rules(name: str) -> RuleSet:
    raw = yaml.safe_load((FIXTURES / "rules" / name).read_text(encoding="utf-8"))
    return RuleSet.model_validate(raw)


def aggregate_status(rules: list[Rule]) -> RuleStatus:
    statuses = {r.status for r in rules if r.affects_verdict}
    return next((s for s in _STATUS_ORDER if s in statuses), RuleStatus.REUSED)


def _judge_input(
    rules: RuleSet,
    *,
    as_of: date,
    period_end: date | None,
    missing_inputs: list[str] | None = None,
    interpretation_unresolved: bool = False,
    compliance: Literal["met", "not_met", "not_applicable"] = "not_applicable",
    **measures: Any,
) -> JudgeInput:
    config = load_project(rules.project)
    policy = config.alert_policy
    relied_on = [r for r in rules.rules if r.affects_verdict]
    return JudgeInput(
        evidence_ids=[e for r in relied_on for e in r.evidence_ids],
        missing_inputs=missing_inputs or [],
        has_formula=all(r.formula_id is not None for r in relied_on),
        has_criterion=bool(relied_on),
        version_conflict=False,
        definition_mismatch=False,
        rule_status=aggregate_status(rules.rules),
        interpretation_unresolved=interpretation_unresolved,
        compliance=compliance,
        margin_caution_ratio=policy.margin_caution_ratio,
        material_deviation_ratio=policy.material_deviation_ratio,
        alert_policy_version=config.alert_policy_version,
        as_of=as_of,
        period_end=period_end,
        **measures,
    )


def run_availability(
    case: dict[str, Any], rules: RuleSet, *, deducted: set[str], as_of: date | None = None
) -> ItemOutcome:
    """Viking Link availability: vl.availability -> margin / target gap / model deviation."""
    params = case["licence_parameters"]
    min_rule = rules.by_comparison("min_ratio")
    target_rule = rules.by_comparison("target_mwh")
    model_rule = rules.by_comparison("model_assumption")
    assert min_rule.threshold and target_rule.threshold and model_rule.threshold

    availability = calc(
        "vl.availability",
        1,
        {
            "rated_capacity_mw": params["rated_capacity_mw"],
            "hours_in_relevant_year": params["hours_per_relevant_year"],
            "outages": [
                {
                    "outage_id": o["outage_id"],
                    "outage_mwh": o["outage_mwh"],
                    "deducted": o["outage_id"] in deducted,
                }
                for o in case["outages"]
            ],
        },
    )
    actual = availability.result["actual_availability_mwh"]
    mpa = availability.intermediates["max_possible_availability_mwh"]
    assert isinstance(actual, Decimal) and isinstance(mpa, Decimal)

    assert min_rule.formula_id and target_rule.formula_id and model_rule.formula_id
    margin = calc(
        min_rule.formula_id,
        min_rule.formula_version or 1,
        {
            "actual_availability_mwh": actual,
            "max_possible_availability_mwh": mpa,
            "minimum_ratio": min_rule.threshold,
            "rated_capacity_mw": params["rated_capacity_mw"],
        },
    )
    gap = calc(
        target_rule.formula_id,
        target_rule.formula_version or 1,
        {
            "actual_availability_mwh": actual,
            "max_possible_availability_mwh": mpa,
            "target_mwh": target_rule.threshold,
        },
    )
    model_ratio = Decimal(model_rule.threshold)
    deviation = calc(
        model_rule.formula_id,
        model_rule.formula_version or 1,
        {
            "actual_availability_mwh": actual,
            "max_possible_availability_mwh": mpa,
            "model_ratio": model_ratio,
        },
    )
    margin_mwh = margin.result["margin_mwh"]
    deviation_mwh = deviation.result["deviation_mwh"]
    model_mwh = deviation.result["model_mwh"]
    below_target = gap.result["below_target"]
    assert isinstance(margin_mwh, Decimal) and isinstance(deviation_mwh, Decimal)
    assert isinstance(model_mwh, Decimal) and isinstance(below_target, bool)

    # The model assumption is a mismatch when it differs from the licence target (01 §6 CASE-2).
    target_pct = Decimal(target_rule.params["target_pct"])
    consistency_mismatch = round_display(model_ratio * 100) != target_pct
    # "met" is the minimum availability (80%); its headroom is already in margin_ratio.
    compliance: Literal["met", "not_met"] = "met" if margin_mwh >= 0 else "not_met"

    effective_as_of = as_of or date.fromisoformat(case["as_of"])
    judge_input = _judge_input(
        rules,
        as_of=effective_as_of,
        period_end=date.fromisoformat(case["relevant_year"]["end"]),
        compliance=compliance,
        margin_ratio=margin_mwh / mpa,
        deviation_ratio=deviation_mwh / model_mwh,
        consistency_mismatch=consistency_mismatch,
        below_target=below_target,
    )
    return ItemOutcome(
        judge_input=judge_input,
        result=judge(judge_input),
        calcs={
            "availability": availability,
            "margin": margin,
            "target_gap": gap,
            "model_deviation": deviation,
        },
    )


def run_cod(case: dict[str, Any], rules: RuleSet) -> ItemOutcome:
    """AT Solar COD: delay days, termination-request date, COD change limit."""
    expected = case["expected"]
    contract_rule = rules.by_comparison("date_not_after")
    term_rule = rules.by_comparison("months_after_cod")
    limit_rule = rules.by_comparison("max_years")
    assert contract_rule.threshold and term_rule.threshold and limit_rule.threshold
    assert contract_rule.formula_id and term_rule.formula_id and limit_rule.formula_id

    as_of = date.fromisoformat(case["as_of"])
    delay = calc(
        contract_rule.formula_id,
        contract_rule.formula_version or 1,
        {"contract_cod": contract_rule.threshold, "actual_cod": expected["actual_cod"]},
    )
    termination = calc(
        term_rule.formula_id,
        term_rule.formula_version or 1,
        {
            "contract_cod": contract_rule.threshold,
            "months_after_cod": int(term_rule.threshold),
            "as_of": as_of,
        },
    )
    change_limit = calc(
        limit_rule.formula_id,
        limit_rule.formula_version or 1,
        {
            "contract_cod": contract_rule.threshold,
            "max_years": int(limit_rule.threshold),
            "as_of": expected["actual_cod"],
        },
    )
    compliance: Literal["met", "not_met"] = "not_met" if delay.result["late"] else "met"
    judge_input = _judge_input(
        rules,
        as_of=as_of,
        period_end=date.fromisoformat(case["period_checked"]["end"]),
        compliance=compliance,
    )
    return ItemOutcome(
        judge_input=judge_input,
        result=judge(judge_input),
        calcs={"delay": delay, "termination": termination, "change_limit": change_limit},
        notes=[r.rule_id for r in rules.rules if not r.affects_verdict and r.status != "reused"],
    )


def run_unevaluable(rules: RuleSet, *, missing_inputs: list[str], as_of: date) -> ItemOutcome:
    """An item whose inputs are missing: no calc runs, judge returns undeterminable."""
    judge_input = _judge_input(rules, as_of=as_of, period_end=None, missing_inputs=missing_inputs)
    return ItemOutcome(judge_input=judge_input, result=judge(judge_input))


def version_candidates(registered: list[dict[str, Any]]) -> list[VersionCandidate]:
    """CASE JSON `registered_documents` -> intake candidates.

    The CASE file has no document id. Dated versions of the same `kind` are treated as versions
    of one document (VL-03 and VL-10 are the two issues of the special conditions); a file with
    no period is its own document, so it always lands in `undated`. The key of a version is its
    file name without the local folder.
    """
    candidates = []
    for entry in registered:
        valid_from = entry.get("effective_from")
        valid_to = entry.get("effective_to")
        dated = valid_from is not None or valid_to is not None
        name = PurePath(entry["file"]).name
        candidates.append(
            VersionCandidate(
                document_key=entry["kind"] if dated else name,
                version_key=name,
                role=entry["kind"],
                valid_from=date.fromisoformat(valid_from) if valid_from else None,
                valid_to=date.fromisoformat(valid_to) if valid_to else None,
            )
        )
    return candidates


def load_mock_clauses(name: str) -> list[ClauseDraft]:
    """MOCK clause texts (`fixtures/clauses`) as the drafts that `ingest` would produce."""
    raw = json.loads((FIXTURES / "clauses" / name).read_text(encoding="utf-8"))
    return [
        ClauseDraft(
            clause_no=c["clause_no"],
            display_no=c["display_no"],
            heading=c["text"].split("\n")[0],
            text=c["text"],
            text_hash=hash_clause_text(c["text"]),
            language="es",
            page_from=None,
            page_to=None,
            bbox=None,
            needs_source_check=False,
        )
        for c in raw["clauses"]
    ]
