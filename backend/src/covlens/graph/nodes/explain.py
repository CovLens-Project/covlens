"""Node `explain` (03 §4.7): split the gap into factors, test hypotheses, ask what is open.

Numbers come from `calc` (`vl.deviation_factors`), outcomes of hypotheses from the tool
results by rule (`graph/explain_core.py`). The model only proposes hypotheses and question
drafts. Re-running in the same round rewrites the rows of each finding (03 §1).
"""

import datetime as dt
import uuid
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models import (
    AuditEvent,
    CalcRecord,
    Explanation,
    Finding,
    Hypothesis,
    InterpretationResult,
    Project,
    Question,
    RuleVersion,
)
from covlens.domain.config import FactorTree, ProjectConfig, load_project
from covlens.domain.draft_checks import find_code_tokens
from covlens.domain.formulas import CalcResult, calc
from covlens.domain.names_ko import EXTRA_METRIC_NAMES
from covlens.domain.types import HypothesisOutcome, RuleStatus
from covlens.graph.compare_core import (
    AVAILABILITY,
    COD_DELAY,
    RuleSpec,
    assess_availability,
    assess_cod,
    group_rules,
)
from covlens.graph.deps import NodeDeps, get_deps, get_sessions
from covlens.graph.explain_core import (
    Check,
    Rejected,
    actuals_outcome,
    args_hash,
    found_outcome,
    is_unexplained,
    parse_check,
    wants_explaining,
)
from covlens.graph.nodes.compare import (
    calc_row,
    check_context,
    read_availability_facts,
    read_cod_facts,
    rule_spec,
)
from covlens.graph.state import RunState
from covlens.llm import LlmError, call
from covlens.llm.explain import (
    CauseInfo,
    Fact,
    FindingSummary,
    HypothesisResult,
    build_hypotheses_payload,
    build_questions_payload,
)
from covlens.llm.prep import MetricInfo
from covlens.llm.rules import EvidenceItem
from covlens.llm.schemas import (
    GetClauseCheck,
    HypothesisSet,
    Interpretation,
    QueryActualsCheck,
    QuestionSet,
    SearchClausesCheck,
)
from covlens.search.hybrid import ClauseFilter
from covlens.tools.actuals import (
    METRIC_DEDUCTED_OUTAGE,
    METRIC_TOTAL_OUTAGE,
    Period,
    query_actuals,
)
from covlens.tools.search import (
    ClauseNotFoundError,
    InvalidEvidenceIdError,
    get_clause,
    search_clauses,
)

NODE = "explain"
FACTORS_FORMULA = "vl.deviation_factors"
ACTOR = "system:explain"
LABELS = ("A", "B")
_RATIO_PLACES = Decimal("0.000001")
_MWH = "MWh"


@dataclass
class Scope:
    session: AsyncSession
    deps: NodeDeps
    state: RunState
    project: Project
    config: ProjectConfig
    run_id: uuid.UUID
    input_set: uuid.UUID
    period: Period
    rules: list[RuleVersion]
    warnings: list[dict[str, Any]] = field(default_factory=list)

    def warn(self, code: str, message: str, **extra: Any) -> None:
        self.warnings.append({"source": NODE, "code": code, "message": message, **extra})


def _dec(value: object) -> Decimal | None:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


# --- factors ---------------------------------------------------------------------------------


def factor_inputs(records: dict[str, CalcRecord]) -> dict[str, Any] | None:
    """Inputs of `vl.deviation_factors` from the finding's own calc records, or None."""
    avail, deviation = records.get("vl.availability"), records.get("vl.model_deviation")
    if avail is None or deviation is None:
        return None
    actual = avail.result["results"].get("actual_availability_mwh")
    mpa = avail.intermediates["intermediates"].get("max_possible_availability_mwh")
    model = deviation.result["results"].get("model_mwh")
    if actual is None or mpa is None or model is None:
        return None
    return {
        "actual_availability_mwh": actual,
        "model_mwh": model,
        "max_possible_availability_mwh": mpa,
        "outages": avail.intermediates["inputs"].get("outages", []),
    }


def _factor_rows(result: CalcResult) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for name, value in result.intermediates.items():
        if not name.startswith("factor.") or not isinstance(value, Decimal):
            continue
        key = name.removeprefix("factor.")
        kind = "model_assumption" if key == "model_assumption" else "outage_event"
        rows.append({"key": key, "kind": kind, "value": float(value), "unit": _MWH})
    residual = result.result["residual_mwh"]
    rows.append({"key": "residual", "kind": "residual", "value": float(residual), "unit": _MWH})  # type: ignore[arg-type]
    return rows


def _tree_for(config: ProjectConfig, rule: RuleVersion | None) -> FactorTree | None:
    if rule is None:
        return None
    return next(
        (
            t
            for t in config.factor_tree
            if t.metric == rule.metric and t.decompose_by == "outage_event"
        ),
        None,
    )


# --- hypothesis checks -----------------------------------------------------------------------


@dataclass
class CheckRun:
    outcome: HypothesisOutcome
    summary: dict[str, Any]


async def _execute(scope: Scope, check: Check, gap: Decimal | None) -> CheckRun:
    session = scope.session
    if isinstance(check, QueryActualsCheck):
        args = check.args
        period = Period(start=args.period_from, end=args.period_to)
        actual = await session.run_sync(
            lambda s: query_actuals(s, scope.input_set, args.metric, period)
        )
        value = actual.value if isinstance(actual.value, Decimal) else None
        outcome = actuals_outcome(None if actual.missing else value, actual.unit, gap)
        return CheckRun(outcome, {"metric": args.metric, "missing": actual.missing,
                                  "rows": len(actual.source_row_ids)})  # fmt: skip
    if isinstance(check, SearchClausesCheck):
        flt = ClauseFilter(
            project_id=scope.project.id,
            reference_date=dt.date.fromisoformat(scope.state["reference_date"]),
        )
        hits = await search_clauses(
            session, scope.deps.need_embedder(), check.args.query, flt, check.args.k
        )
        return CheckRun(
            found_outcome(bool(hits)),
            {"hits": len(hits), "evidence_ids": [h.evidence_id for h in hits[:5]]},
        )
    if not isinstance(check, GetClauseCheck):
        raise TypeError(f"unexpected check {type(check).__name__}")
    try:
        detail = await get_clause(session, check.args.evidence_id)
    except (ClauseNotFoundError, InvalidEvidenceIdError):
        return CheckRun(found_outcome(False), {"found": False})
    return CheckRun(found_outcome(True), {"found": True, "evidence_id": detail.evidence_id})


def _audit(scope: Scope, finding: Finding, event: str, data: dict[str, Any]) -> None:
    scope.session.add(
        AuditEvent(run_id=scope.run_id, actor=ACTOR, event=event, target=str(finding.id), data=data)
    )


async def _check_hypothesis(
    scope: Scope,
    finding: Finding,
    raw_check: object,
    metric_keys: set[str],
    evidence_ids: set[str],
    gap: Decimal | None,
) -> tuple[HypothesisOutcome, dict[str, Any]]:
    """Returns the outcome and what to store as the hypothesis `check` (no raw arguments)."""
    parsed = parse_check(raw_check, metric_keys, evidence_ids)
    if isinstance(parsed, Rejected):
        # Not executed; counted as "no evidence" and kept in the audit trail (03 §4.7).
        _audit(scope, finding, "hypothesis_check_rejected", {"reason": parsed.code,
               "detail": parsed.detail})  # fmt: skip
        tool = parsed.detail if parsed.code == "tool_not_allowed" else None
        return HypothesisOutcome.NO_EVIDENCE, {"tool": tool, "rejected": parsed.code}
    run = await _execute(scope, parsed, gap)
    _audit(
        scope,
        finding,
        "hypothesis_check",
        {"tool": parsed.tool, "args_hash": args_hash(parsed), "result": run.summary,
         "outcome": run.outcome.value},
    )  # fmt: skip
    return run.outcome, {"tool": parsed.tool, "args_hash": args_hash(parsed)}


# --- per finding -----------------------------------------------------------------------------


def _facts(records: dict[str, CalcRecord]) -> list[Fact]:
    facts: list[Fact] = []
    for formula_id, record in records.items():
        for key, value in record.result["results"].items():
            if isinstance(value, bool) or _dec(value) is None or isinstance(value, dict | list):
                continue
            unit = _MWH if key.endswith("_mwh") else ""
            facts.append(Fact(label=f"{formula_id}.{key}", value=str(value), unit=unit))
    return facts


async def _clear(session: AsyncSession, finding_id: uuid.UUID) -> None:
    """Drop what a previous pass wrote for this finding (explanation rows and previews)."""
    explanation_ids = list(
        await session.scalars(select(Explanation.id).where(Explanation.finding_id == finding_id))
    )
    if explanation_ids:
        await session.execute(
            delete(Hypothesis).where(Hypothesis.explanation_id.in_(explanation_ids))
        )
        await session.execute(delete(Question).where(Question.explanation_id.in_(explanation_ids)))
        await session.execute(delete(Explanation).where(Explanation.id.in_(explanation_ids)))
    previews = list(
        await session.scalars(
            select(InterpretationResult.calc_record_id).where(
                InterpretationResult.finding_id == finding_id
            )
        )
    )
    await session.execute(
        delete(InterpretationResult).where(InterpretationResult.finding_id == finding_id)
    )
    await session.execute(
        delete(CalcRecord).where(
            CalcRecord.finding_id == finding_id,
            (CalcRecord.id.in_([p for p in previews if p is not None]))
            | (CalcRecord.formula_id == FACTORS_FORMULA),
        )
    )
    await session.flush()


async def _preview(scope: Scope, finding: Finding, rule: RuleVersion) -> None:
    """Compute each reading of an ambiguous rule with the shared assembly (03 §4.7)."""
    readings = rule.interpretations or []
    if not readings:
        return
    if len(readings) > len(LABELS):
        scope.warn("interpretations_truncated", "only two readings are previewed",
                   item_key=finding.item_key)  # fmt: skip
    prep = scope.state.get("prep") or {}
    model_prep, actuals_prep = prep.get("model"), prep.get("actuals")
    model_failed = model_prep is not None and model_prep["status"] == "failed"
    actuals_failed = actuals_prep is not None and actuals_prep["status"] == "failed"
    ctx = check_context(scope.config, scope.state)
    specs = [rule_spec(r) for r in scope.rules]
    lead_id = str(rule.id)
    for label, raw in zip(LABELS, readings, strict=False):
        reading = Interpretation.model_validate(raw)
        swapped: list[RuleSpec] = [
            s.model_copy(
                update={
                    "threshold": reading.threshold.value,
                    "unit": reading.threshold.unit or "",
                    "status": RuleStatus.RUN_APPROVED,  # a preview of this reading as if chosen
                }
            )
            if s.rule_id == lead_id
            else s
            for s in specs
        ]
        group = next(
            (g for g in group_rules(swapped) if any(r.rule_id == lead_id for r in g.rules)), None
        )
        if group is None or group.family not in (AVAILABILITY, COD_DELAY):
            continue
        if group.family == AVAILABILITY:
            facts, _, _ = await read_availability_facts(
                scope.session, group=group, project=scope.project, config=scope.config,
                ids=(scope.run_id, scope.input_set), period=scope.period,
                model_failed=model_failed, actuals_failed=actuals_failed,
            )  # fmt: skip
            assessment = assess_availability(group, facts, ctx)
        else:
            cod = await read_cod_facts(
                scope.session, group=group, input_set=scope.input_set, period=scope.period,
                actuals_failed=actuals_failed,
            )  # fmt: skip
            assessment = assess_cod(group, cod, ctx)
        record = assessment.calcs.get("margin") or assessment.calcs.get("delay")
        row_id: uuid.UUID | None = None
        if record is not None:
            row = calc_row(finding.id, record)
            scope.session.add(row)
            await scope.session.flush()
            row_id = row.id
        scope.session.add(
            InterpretationResult(
                finding_id=finding.id,
                label=label,
                description=reading.description,
                calc_record_id=row_id,
                verdict=assessment.result.verdict.value,
            )
        )


async def _explain_finding(
    scope: Scope, finding: Finding, rule: RuleVersion | None, records: dict[str, CalcRecord]
) -> uuid.UUID:
    tree = _tree_for(scope.config, rule)
    factors: list[dict[str, Any]] = []
    ratio: Decimal | None = None
    inputs = factor_inputs(records) if tree is not None else None
    if inputs is not None:
        result = calc(FACTORS_FORMULA, 1, inputs)
        scope.session.add(calc_row(finding.id, result))
        factors = _factor_rows(result)
        raw_ratio = result.result["residual_ratio"]
        if not isinstance(raw_ratio, Decimal):
            raise TypeError("residual_ratio is not a decimal")
        ratio = raw_ratio.quantize(_RATIO_PLACES)

    evidence = [e for e in finding.evidence if e.get("kind") == "clause"]
    known = {e["evidence_id"] for e in evidence}
    metric_keys = {m.key for m in scope.config.metrics} | {
        METRIC_TOTAL_OUTAGE,
        METRIC_DEDUCTED_OUTAGE,
    }
    summary = FindingSummary(
        item_key=finding.item_key,
        verdict=finding.verdict,
        reason_codes=list(finding.reason_codes),
        facts=_facts(records),
    )
    metrics = [MetricInfo(key=m.key, name_ko=m.name_ko, unit=m.unit) for m in scope.config.metrics]
    metrics += [
        MetricInfo(key=k, name_ko=EXTRA_METRIC_NAMES.get(k, k), unit=_MWH)
        for k in (METRIC_TOTAL_OUTAGE, METRIC_DEDUCTED_OUTAGE)
    ]
    causes = [CauseInfo(key=c.key, name_ko=c.name_ko) for c in scope.config.cause_dictionary]
    factor_facts = [Fact(label=f["key"], value=str(f["value"]), unit=f["unit"]) for f in factors]
    evidence_items = [
        EvidenceItem(evidence_id=e["evidence_id"], text=e["excerpt"], label=e["clause_no"])
        for e in evidence
    ]
    # Clause numbers and document ids are shown as they are: not codes (find_code_tokens).
    shown_labels = [e["clause_no"] for e in evidence]
    ctx = scope.deps.llm_context(scope.run_id, NODE)
    ctx.evidence_ids = sorted(known)
    proposed: list[Any] = []
    feedback: list[str] = []
    # One regeneration when a sentence shows a code or key, then a warning (D-06, 03 §4.8 style).
    for attempt in range(2):
        payload = build_hypotheses_payload(
            summary, factor_facts, causes, evidence_items, metrics=metrics,
            prior_feedback=feedback,
        )  # fmt: skip
        try:
            answer = await call("hypotheses", payload, ctx=ctx)
            if not isinstance(answer, HypothesisSet):
                raise TypeError("hypotheses answer has the wrong type")
        except LlmError as exc:
            scope.warn("llm_failed", "hypotheses unavailable", item_key=finding.item_key,
                       error=type(exc).__name__)  # fmt: skip
            break
        proposed = list(answer.hypotheses)
        feedback = [
            f"hypothesis {n + 1}: code_token ({t}) - use the Korean name given in the input"
            for n, h in enumerate(proposed)
            for t in find_code_tokens(h.statement, shown_labels)
        ]
        if not feedback:
            break
        if attempt == 0:
            _audit(scope, finding, "hypothesis_code_token_retry", {"count": len(feedback)})
    for n, h in enumerate(proposed):
        tokens = find_code_tokens(h.statement, shown_labels)
        if tokens:
            scope.warn("code_token_in_hypothesis", "a hypothesis shows a code or key",
                       item_key=finding.item_key, hypothesis=n + 1, tokens=tokens)  # fmt: skip

    deviation = finding.deviation if isinstance(finding.deviation, dict) else {}
    gap = _dec(deviation.get("value")) if deviation.get("unit") == _MWH else None
    gap = abs(gap) if gap is not None else None
    explanation = Explanation(
        finding_id=finding.id, factors=factors, residual_ratio=ratio, unexplained=False
    )
    scope.session.add(explanation)
    await scope.session.flush()

    by_id = {e["evidence_id"]: e for e in evidence}
    results: list[HypothesisResult] = []
    for h in proposed:
        outcome, stored_check = await _check_hypothesis(
            scope, finding, h.check, metric_keys, known, gap
        )
        cited = [i for i in h.evidence_ids if i in by_id]
        scope.session.add(
            Hypothesis(
                explanation_id=explanation.id, text=h.statement, check=stored_check,
                outcome=outcome.value, evidence=[by_id[i] for i in cited],
            )
        )  # fmt: skip
        results.append(HypothesisResult(statement=h.statement, outcome=outcome, evidence_ids=cited))

    threshold = tree.residual_threshold_ratio if tree is not None else None
    explanation.unexplained = is_unexplained(ratio, threshold, [r.outcome for r in results])
    if explanation.unexplained:
        # SR-21, AC-05: an unsettled cause turns into questions for the local people.
        summary = summary.model_copy(update={"unexplained": True})
        try:
            asked = await call("questions", build_questions_payload(summary, results), ctx=ctx)
            if not isinstance(asked, QuestionSet):
                raise TypeError("questions answer has the wrong type")
            if not asked.questions:
                # 03 §4.7: an unsettled cause should grow the questions; say so, don't pass.
                scope.warn("no_questions", "unexplained finding got no question",
                           item_key=finding.item_key)  # fmt: skip
            for n, q in enumerate(asked.questions):
                tokens = find_code_tokens(f"{q.text} {q.reason}", shown_labels)
                if tokens:
                    scope.warn(
                        "code_token_in_question",
                        "a question shows a code or key",
                        item_key=finding.item_key,
                        question=n + 1,
                        tokens=tokens,
                    )
                scope.session.add(
                    Question(explanation_id=explanation.id, to_role=q.to_role, text=q.text,
                             reason=q.reason)
                )  # fmt: skip
        except LlmError as exc:
            scope.warn("llm_failed", "questions unavailable", item_key=finding.item_key,
                       error=type(exc).__name__)  # fmt: skip
    await scope.session.flush()
    return explanation.id


async def run(state: RunState) -> dict[str, Any]:
    if not state.get("needs_explain"):
        return {"explanation_ids": []}
    sessions = get_sessions()
    deps = get_deps()
    ids = [uuid.UUID(i) for i in state.get("finding_ids") or []]
    explanation_ids: list[str] = []
    unexplained = 0
    async with sessions() as session, session.begin():
        project = await session.get(Project, uuid.UUID(state["project_id"]))
        if project is None:
            raise LookupError(f"project {state['project_id']} not found")
        rule_ids = [uuid.UUID(i) for i in state.get("rule_version_ids") or []]
        rules = (
            list(await session.scalars(select(RuleVersion).where(RuleVersion.id.in_(rule_ids))))
            if rule_ids
            else []
        )
        order = {i: n for n, i in enumerate(rule_ids)}
        rules.sort(key=lambda r: order[r.id])
        scope = Scope(
            session=session, deps=deps, state=state, project=project,
            config=load_project(project.config_key), run_id=uuid.UUID(state["run_id"]),
            input_set=uuid.UUID(state["input_set_id"]), rules=rules,
            period=Period(start=dt.date.fromisoformat(state["period"]["start"]),
                          end=dt.date.fromisoformat(state["period"]["end"])),
        )  # fmt: skip
        findings = list(
            await session.scalars(
                select(Finding).where(Finding.id.in_(ids)).order_by(Finding.item_key)
            )
        )
        by_rule = {r.id: r for r in rules}
        for finding in findings:
            await _clear(session, finding.id)
            if not wants_explaining(
                finding.verdict, finding.flags, finding.reason_codes, finding.deviation
            ):
                continue
            rule = by_rule.get(finding.rule_version_id) if finding.rule_version_id else None
            # Read before the previews add their own records to the finding.
            records = {
                r.formula_id: r
                for r in await session.scalars(
                    select(CalcRecord)
                    .where(CalcRecord.finding_id == finding.id)
                    .order_by(CalcRecord.created_at, CalcRecord.id)
                )
            }
            if rule is not None:
                await _preview(scope, finding, rule)
            # A held item has no calculation, hence no gap to explain: only its readings.
            if not records:
                continue
            explanation_id = await _explain_finding(scope, finding, rule, records)
            explanation_ids.append(str(explanation_id))
            if (await session.get(Explanation, explanation_id)).unexplained:  # type: ignore[union-attr]
                unexplained += 1
    return {
        "explanation_ids": explanation_ids,
        "warnings": scope.warnings,
        "step_summary": {"explained": len(explanation_ids), "unexplained": unexplained},
    }
