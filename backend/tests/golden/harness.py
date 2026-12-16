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
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict

from covlens.domain.config import load_project
from covlens.domain.formulas.vl import OutageInput
from covlens.domain.types import RuleStatus
from covlens.domain.versions import VersionCandidate
from covlens.graph.compare_core import (
    Assessment,
    AvailabilityFacts,
    CheckContext,
    CodFacts,
    RuleGroup,
    RuleSpec,
    assess_availability,
    assess_cod,
    assess_unevaluable,
    group_rules,
)
from covlens.ingest.clauses import ClauseDraft, hash_clause_text

FIXTURES = Path(__file__).parents[1] / "fixtures"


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


ItemOutcome = Assessment


def load_case(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / "cases" / name).read_text(encoding="utf-8"))
    return data


def load_rules(name: str) -> RuleSet:
    raw = yaml.safe_load((FIXTURES / "rules" / name).read_text(encoding="utf-8"))
    return RuleSet.model_validate(raw)


def to_spec(rule: Rule) -> RuleSpec:
    """Fixture rule -> the object compare takes (the node builds the same from a DB row)."""
    return RuleSpec(
        rule_id=rule.rule_id,
        slot_key=rule.slot_key,
        metric=rule.metric,
        formula_id=rule.formula_id,
        threshold=rule.threshold,
        unit="MWh" if rule.comparison == "target_mwh" else "",
        status=rule.status,
        evidence_ids=rule.evidence_ids,
        affects_verdict=rule.affects_verdict,
    )


def context(rules: RuleSet, *, as_of: date, period_end: date | None) -> CheckContext:
    config = load_project(rules.project)
    policy = config.alert_policy
    return CheckContext(
        as_of=as_of,
        period_end=period_end,
        margin_caution_ratio=policy.margin_caution_ratio,
        material_deviation_ratio=policy.material_deviation_ratio,
        alert_policy_version=config.alert_policy_version,
    )


def _group(rules: RuleSet, family: str) -> RuleGroup:
    specs = [to_spec(r) for r in rules.rules if r.affects_verdict]
    return next(g for g in group_rules(specs) if g.family == family)


def run_availability(
    case: dict[str, Any], rules: RuleSet, *, deducted: set[str], as_of: date | None = None
) -> ItemOutcome:
    """Viking Link availability through compare_core (the code the node runs)."""
    params = case["licence_parameters"]
    model_rule = rules.find("model_assumption")
    facts = AvailabilityFacts(
        rated_capacity_mw=Decimal(str(params["rated_capacity_mw"])),
        hours_in_relevant_year=Decimal(str(params["hours_per_relevant_year"])),
        outages=[
            OutageInput(
                outage_id=o["outage_id"],
                outage_mwh=Decimal(str(o["outage_mwh"])),
                deducted=o["outage_id"] in deducted,
            )
            for o in case["outages"]
        ],
        model_ratio=Decimal(model_rule.threshold) if model_rule and model_rule.threshold else None,
    )
    ctx = context(
        rules,
        as_of=as_of or date.fromisoformat(case["as_of"]),
        period_end=date.fromisoformat(case["relevant_year"]["end"]),
    )
    return assess_availability(_group(rules, "vl.margin_to_min"), facts, ctx)


def run_cod(case: dict[str, Any], rules: RuleSet) -> ItemOutcome:
    """AT Solar COD through compare_core."""
    contract_rule = rules.by_comparison("date_not_after")
    assert contract_rule.threshold
    facts = CodFacts(
        contract_cod=date.fromisoformat(contract_rule.threshold),
        actual_cod=date.fromisoformat(case["expected"]["actual_cod"]),
    )
    ctx = context(
        rules,
        as_of=date.fromisoformat(case["as_of"]),
        period_end=date.fromisoformat(case["period_checked"]["end"]),
    )
    outcome = assess_cod(_group(rules, "at.cod_delay_days"), facts, ctx)
    notes = [r.rule_id for r in rules.rules if not r.affects_verdict and r.status != "reused"]
    return outcome.model_copy(update={"notes": notes})


def run_unevaluable(rules: RuleSet, *, missing_inputs: list[str], as_of: date) -> ItemOutcome:
    """An item whose inputs are missing: no calc runs, judge returns undeterminable."""
    ctx = context(rules, as_of=as_of, period_end=None)
    return assess_unevaluable([to_spec(r) for r in rules.rules], ctx, missing_inputs=missing_inputs)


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
