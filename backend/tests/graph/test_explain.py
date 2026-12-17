"""D-06: the `explain` node (03 §4.7) on DB rows shaped like CASE-2, with a scripted fake LLM.

Facts are invented MOCK data (the same world as `test_compare`). Tools are the real ones
except where a test counts calls.
"""

import datetime as dt
import json
from decimal import Decimal
from typing import Any

import pytest
from langchain_core.runnables.config import var_child_runnable_config
from sqlalchemy import Engine, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Session

from covlens.db.models import (
    AuditEvent,
    CalcRecord,
    Explanation,
    Finding,
    Hypothesis,
    InterpretationResult,
    Question,
    RuleVersion,
)
from covlens.domain.formulas import calc
from covlens.domain.types import HypothesisOutcome, Verdict
from covlens.graph.deps import DEPS_KEY, SESSION_FACTORY_KEY, NodeDeps
from covlens.graph.explain_core import actuals_outcome, is_unexplained
from covlens.graph.nodes import explain
from covlens.graph.state import RunState
from covlens.llm.calllog import InMemoryCallLog
from covlens.llm.fake import FakeBackend, FakeReply
from covlens.llm.schemas import Hypothesis as LlmHypothesis
from covlens.llm.schemas import (
    HypothesisSet,
    Interpretation,
    QueryActualsArgs,
    QueryActualsCheck,
    QuestionSet,
    Threshold,
)
from covlens.search.embedder import FakeEmbedder
from graph.test_compare import World, run_node

Sessions = async_sessionmaker[AsyncSession]
MAIN = "availability_target:availability_pct:vl.margin_to_min"
PERIOD = (dt.date(2025, 4, 1), dt.date(2026, 3, 31))


@pytest.fixture
def vl(migrated_engine: Engine) -> World:
    return World(migrated_engine, "VL")


@pytest.fixture
def backend() -> FakeBackend:
    return FakeBackend()


@pytest.fixture
def deps(backend: FakeBackend) -> NodeDeps:
    return NodeDeps(embedder=FakeEmbedder(), call_log=InMemoryCallLog(), llm_backend=backend)


async def explain_state(world: World, sessions: Sessions) -> RunState:
    update = await run_node(world.state(), sessions)
    state = world.state()
    state["finding_ids"] = update["finding_ids"]
    state["needs_explain"] = update["needs_explain"]
    return state


async def run_explain(state: RunState, sessions: Sessions, deps: NodeDeps) -> dict[str, Any]:
    token = var_child_runnable_config.set(
        {"configurable": {SESSION_FACTORY_KEY: sessions, DEPS_KEY: deps}}
    )
    try:
        return await explain.run(state)
    finally:
        var_child_runnable_config.reset(token)


def actuals_check(metric: str) -> QueryActualsCheck:
    return QueryActualsCheck(
        tool="query_actuals",
        args=QueryActualsArgs(metric=metric, period_from=PERIOD[0], period_to=PERIOD[1]),
    )


def script(backend: FakeBackend, *checks: Any) -> None:
    hypotheses = [
        LlmHypothesis(statement=f"모의 가설 {i}", check=check) for i, check in enumerate(checks)
    ]
    backend.queue("hypotheses", FakeReply(output=HypothesisSet(hypotheses=hypotheses)))


async def explanation_of(sessions: Sessions, world: World, key: str = MAIN) -> Explanation:
    async with sessions() as s:
        finding = await s.scalar(
            select(Finding).where(Finding.run_id == world.run_id, Finding.item_key == key)
        )
        return (
            await s.scalars(select(Explanation).where(Explanation.finding_id == finding.id))
        ).one()  # type: ignore[union-attr]


async def rows(sessions: Sessions, model: Any, **where: Any) -> list[Any]:
    async with sessions() as s:
        return list((await s.scalars(select(model).filter_by(**where))).all())


def make_world(vl: World) -> None:
    vl.vl_inputs()
    vl.vl_rules()


# --- the formula ----------------------------------------------------------------------------

CASE2 = {
    "actual_availability_mwh": "10641400",
    "model_mwh": "11658780",
    "max_possible_availability_mwh": "12272400",
    "outages": [
        {"outage_id": "OUT-2025-01", "outage_mwh": "455000", "deducted": False},
        {"outage_id": "OUT-2025-02", "outage_mwh": "705600", "deducted": True},
        {"outage_id": "OUT-2025-03", "outage_mwh": "1176000", "deducted": False},
    ],
}


def test_factors_and_residual_add_up_to_the_gap_case2() -> None:
    result = calc("vl.deviation_factors", 1, CASE2)
    assert result.result["deviation_mwh"] == Decimal(-1017380)
    assert result.intermediates["factor.OUT-2025-01"] == Decimal(-455000)
    assert result.intermediates["factor.OUT-2025-03"] == Decimal(-1176000)
    assert "factor.OUT-2025-02" not in result.intermediates  # deducted: no effect
    assert result.intermediates["factor.model_assumption"] == Decimal(613620)
    factors = sum(v for k, v in result.intermediates.items() if k.startswith("factor."))
    assert factors + result.result["residual_mwh"] == result.result["deviation_mwh"]  # type: ignore[operator]
    assert result.result["residual_mwh"] == 0
    assert result.result["residual_ratio"] == 0


def test_uncovered_part_stays_in_the_residual() -> None:
    partial = {**CASE2, "outages": CASE2["outages"][:2]}  # the 1,176,000 MWh outage is unknown
    result = calc("vl.deviation_factors", 1, partial)
    assert result.result["residual_mwh"] == Decimal(-1176000)
    assert result.result["residual_ratio"] == Decimal(1176000) / Decimal(1017380)


def test_unexplained_rule_has_two_conditions() -> None:
    supported, open_ = HypothesisOutcome.SUPPORTED, HypothesisOutcome.UNCERTAIN
    threshold = Decimal("0.10")
    assert is_unexplained(Decimal("0.11"), threshold, [supported])
    assert not is_unexplained(Decimal("0.10"), threshold, [supported])
    assert is_unexplained(Decimal("0"), threshold, [open_])
    assert is_unexplained(None, None, [])
    assert not is_unexplained(None, None, [open_, supported])


def test_energy_actuals_are_held_against_the_gap_by_rule() -> None:
    gap = Decimal(1017380)
    assert actuals_outcome(Decimal(2336600), "MWh", gap) == HypothesisOutcome.SUPPORTED
    assert actuals_outcome(Decimal(0), "MWh", gap) == HypothesisOutcome.REFUTED
    assert actuals_outcome(Decimal(10), "MWh", gap) == HypothesisOutcome.UNCERTAIN
    assert actuals_outcome(Decimal("0.9"), "ratio", gap) == HypothesisOutcome.UNCERTAIN
    assert actuals_outcome(None, "MWh", gap) == HypothesisOutcome.NO_EVIDENCE


# --- the node -------------------------------------------------------------------------------


async def test_case2_factors_residual_and_supported_cause(
    vl: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps
) -> None:
    make_world(vl)
    state = await explain_state(vl, sessions)
    script(backend, actuals_check("total_outage_mwh"))
    update = await run_explain(state, sessions, deps)
    exp = await explanation_of(sessions, vl)
    assert update["explanation_ids"] == [str(exp.id)]
    values = {f["key"]: f["value"] for f in exp.factors}
    assert values["OUT-2025-01"] == -455000.0
    assert values["OUT-2025-03"] == -1176000.0
    assert values["model_assumption"] == 613620.0
    assert sum(values.values()) == -1017380.0  # factors + residual = gap
    assert values["residual"] == 0.0
    assert exp.residual_ratio == 0
    assert exp.unexplained is False
    (hyp,) = await rows(sessions, Hypothesis, explanation_id=exp.id)
    assert hyp.outcome == "supported"
    assert await rows(sessions, Question, explanation_id=exp.id) == []
    async with sessions() as s:
        finding = await s.scalar(
            select(Finding).where(Finding.item_key == MAIN, Finding.run_id == vl.run_id)
        )
        records = {
            r.formula_id: r
            for r in await s.scalars(select(CalcRecord).where(CalcRecord.finding_id == finding.id))
        }  # type: ignore[union-attr]
    assert records["vl.deviation_factors"].formula_version == "1"
    assert Decimal(records["vl.deviation_factors"].result["results"]["residual_mwh"]) == 0


async def test_residual_over_ten_percent_is_unexplained_and_asks(
    vl: World,
    sessions: Sessions,
    backend: FakeBackend,
    deps: NodeDeps,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    make_world(vl)
    state = await explain_state(vl, sessions)
    real = explain.factor_inputs

    def drop_notice_only(records: Any) -> Any:
        inputs = real(records)
        inputs["outages"] = [o for o in inputs["outages"] if o["outage_id"] != "OUT-2025-03"]
        return inputs

    monkeypatch.setattr(explain, "factor_inputs", drop_notice_only)
    script(backend, actuals_check("total_outage_mwh"))  # supported, yet the residual decides
    await run_explain(state, sessions, deps)
    exp = await explanation_of(sessions, vl)
    assert exp.residual_ratio is not None and exp.residual_ratio > Decimal("0.10")
    assert exp.unexplained is True
    assert len(await rows(sessions, Question, explanation_id=exp.id)) >= 1
    assert [r.task for r in deps.call_log.records if r.task == "questions"] == ["questions"]  # type: ignore[union-attr]


async def test_unexplained_finding_with_no_open_hypothesis_still_gets_a_question(
    vl: World,
    sessions: Sessions,
    backend: FakeBackend,
    deps: NodeDeps,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # I-48 P9: an unexplained finding whose hypotheses were all settled has no open hypothesis
    # to ask about; 03 §4.7 still wants the questions to grow, so the model is told to ask
    # what is unexplained, and an empty answer is reported instead of passing silently.
    make_world(vl)
    state = await explain_state(vl, sessions)
    real = explain.factor_inputs

    def drop_notice_only(records: Any) -> Any:
        inputs = real(records)
        inputs["outages"] = [o for o in inputs["outages"] if o["outage_id"] != "OUT-2025-03"]
        return inputs

    monkeypatch.setattr(explain, "factor_inputs", drop_notice_only)
    script(backend, actuals_check("total_outage_mwh"))  # supported: nothing is left open
    backend.queue("questions", FakeReply(output=QuestionSet(questions=[])))
    update = await run_explain(state, sessions, deps)
    exp = await explanation_of(sessions, vl)
    assert exp.unexplained is True
    assert await rows(sessions, Question, explanation_id=exp.id) == []
    assert [w["code"] for w in update["warnings"]] == ["no_questions"]
    (asked,) = [r for r in backend.requests if r.spec.name == "questions"]
    body = json.loads(asked.payload.input)
    assert body["open_hypotheses"] == [] and body["finding"]["unexplained"] is True
    assert "unexplained" in asked.system_prompt and "최소 하나" in asked.system_prompt


def _coded_then(backend: FakeBackend, second: str) -> None:
    check = actuals_check("total_outage_mwh")
    first = HypothesisSet(
        hypotheses=[LlmHypothesis(statement="actual_availability_mwh 가 낮다.", check=check)]
    )
    again = HypothesisSet(hypotheses=[LlmHypothesis(statement=second, check=check)])
    backend.queue("hypotheses", FakeReply(output=first), FakeReply(output=again))


async def test_hypothesis_with_a_code_is_asked_again_once(
    vl: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps
) -> None:
    make_world(vl)
    state = await explain_state(vl, sessions)
    _coded_then(backend, "실제 가용량이 모델 가정보다 낮은 이유를 확인해야 한다.")
    update = await run_explain(state, sessions, deps)
    asked = [r for r in backend.requests if r.spec.name == "hypotheses"]
    assert len(asked) == 2
    assert "prior_feedback" not in json.loads(asked[0].payload.input)
    assert "actual_availability_mwh" in json.loads(asked[1].payload.input)["prior_feedback"][0]
    exp = await explanation_of(sessions, vl)
    (hyp,) = await rows(sessions, Hypothesis, explanation_id=exp.id)
    assert "_" not in hyp.text
    assert not [w for w in update["warnings"] if w["code"] == "code_token_in_hypothesis"]


async def test_hypothesis_code_left_after_the_retry_is_a_warning(
    vl: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps
) -> None:
    make_world(vl)
    state = await explain_state(vl, sessions)
    _coded_then(backend, "deviation_mwh 의 원인을 확인해야 한다.")
    update = await run_explain(state, sessions, deps)
    assert len([r for r in backend.requests if r.spec.name == "hypotheses"]) == 2
    (warning,) = [w for w in update["warnings"] if w["code"] == "code_token_in_hypothesis"]
    assert warning["tokens"] == ["deviation_mwh"]


async def test_hypothesis_input_of_the_node_has_names_and_grouped_numbers(
    vl: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps
) -> None:
    make_world(vl)
    state = await explain_state(vl, sessions)
    script(backend, actuals_check("total_outage_mwh"))
    await run_explain(state, sessions, deps)
    (asked,) = [r for r in backend.requests if r.spec.name == "hypotheses"]
    raw = asked.payload.input
    for key in ("actual_availability_mwh", "model_mwh", "deviation_mwh", "model_assumption"):
        assert key not in raw, key
    body = json.loads(raw)
    names = [f["name"] for f in body["finding"]["facts"]] + [
        f["name"] for f in body["factor_breakdown"]
    ]
    assert "실제 가용량" in names and "모델이 가정한 정전분" in names
    assert "10,641,400" in [f["value"] for f in body["finding"]["facts"]]


async def test_no_supported_hypothesis_is_unexplained(
    vl: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps
) -> None:
    make_world(vl)
    state = await explain_state(vl, sessions)
    script(backend, actuals_check("availability_pct"))  # no such actual: no evidence
    await run_explain(state, sessions, deps)
    exp = await explanation_of(sessions, vl)
    assert exp.residual_ratio == 0
    assert exp.unexplained is True
    (hyp,) = await rows(sessions, Hypothesis, explanation_id=exp.id)
    assert hyp.outcome == "no_evidence"
    assert len(await rows(sessions, Question, explanation_id=exp.id)) == 1


async def test_tool_outside_the_three_is_not_run(
    vl: World,
    sessions: Sessions,
    backend: FakeBackend,
    deps: NodeDeps,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    make_world(vl)
    state = await explain_state(vl, sessions)
    calls: list[str] = []
    for name in ("query_actuals", "search_clauses", "get_clause"):
        monkeypatch.setattr(explain, name, lambda *a, _n=name, **k: calls.append(_n))
    # A model answer that got past the schema (built without validation) naming a fourth tool.
    bad = LlmHypothesis.model_construct(
        cause_key=None, statement="모의 가설", check={"tool": "run_sql", "args": {"q": "x"}},
        evidence_ids=[],
    )  # fmt: skip
    backend.queue("hypotheses", FakeReply(output=HypothesisSet.model_construct(hypotheses=[bad])))
    await run_explain(state, sessions, deps)
    assert calls == []
    exp = await explanation_of(sessions, vl)
    (hyp,) = await rows(sessions, Hypothesis, explanation_id=exp.id)
    assert hyp.outcome == "no_evidence"
    assert hyp.check["rejected"] == "tool_not_allowed"
    assert exp.unexplained is True
    events = await rows(sessions, AuditEvent, run_id=vl.run_id, event="hypothesis_check_rejected")
    assert [e.data["reason"] for e in events] == ["tool_not_allowed"]


async def test_checks_are_recorded_in_the_audit_trail(
    vl: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps
) -> None:
    make_world(vl)
    state = await explain_state(vl, sessions)
    script(backend, actuals_check("total_outage_mwh"), actuals_check("deducted_outage_mwh"))
    await run_explain(state, sessions, deps)
    events = await rows(sessions, AuditEvent, run_id=vl.run_id, event="hypothesis_check")
    assert len(events) == 2
    for e in events:
        assert e.data["tool"] == "query_actuals"
        assert len(e.data["args_hash"]) == 16
        assert e.data["outcome"] in {"supported", "uncertain"}
        assert e.target is not None
    assert {e.data["result"]["metric"] for e in events} == {
        "total_outage_mwh",
        "deducted_outage_mwh",
    }


async def test_interpretation_candidates_are_previewed_per_reading(
    vl: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps, migrated_engine: Engine
) -> None:
    vl.vl_inputs()
    vl.vl_rules(status="needs_human")

    def reading(label: str, value: str) -> dict[str, Any]:
        return Interpretation(
            label=label, description=f"모의 해석 {label}", metric="availability_pct",
            comparator=">=", threshold=Threshold(value=value, unit="ratio"),
            formula_id="vl.margin_to_min", evidence_ids=["c1"],
        ).model_dump(mode="json")  # fmt: skip

    with Session(migrated_engine) as s, s.begin():
        lead = s.get(RuleVersion, vl.rules[0])
        assert lead is not None
        lead.interpretations = [reading("A", "0.80"), reading("B", "0.90")]
    state = await explain_state(vl, sessions)
    update = await run_explain(state, sessions, deps)
    async with sessions() as s:
        finding = await s.scalar(
            select(Finding).where(Finding.run_id == vl.run_id, Finding.item_key == MAIN)
        )
        assert finding is not None and finding.verdict == Verdict.UNDETERMINABLE
        previews = list(
            await s.scalars(
                select(InterpretationResult)
                .where(InterpretationResult.finding_id == finding.id)
                .order_by(InterpretationResult.label)
            )
        )
    assert [p.label for p in previews] == ["A", "B"]
    assert previews[0].verdict != previews[1].verdict  # 86.71% passes 80% but not 90%
    assert all(p.calc_record_id is not None for p in previews)
    assert update["explanation_ids"] == []  # a held item has no gap to explain
    tasks = [r.spec.name for r in backend.requests]
    assert tasks == []  # no hypotheses, and the readings are not asked for again


async def test_nothing_to_explain_makes_no_llm_call(
    vl: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps
) -> None:
    make_world(vl)
    state = await explain_state(vl, sessions)
    state["needs_explain"] = False
    update = await run_explain(state, sessions, deps)
    assert update == {"explanation_ids": []}
    assert backend.requests == []


async def test_rerun_adds_no_rows(
    vl: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps
) -> None:
    make_world(vl)
    state = await explain_state(vl, sessions)
    script(backend, actuals_check("availability_pct"))
    script(backend, actuals_check("availability_pct"))

    async def counts() -> list[int]:
        out: list[int] = []
        async with sessions() as s:
            ids = list(await s.scalars(select(Finding.id).where(Finding.run_id == vl.run_id)))
            exp = list(
                await s.scalars(select(Explanation.id).where(Explanation.finding_id.in_(ids)))
            )
            for model, col, keys in (
                (Explanation, Explanation.finding_id, ids),
                (Hypothesis, Hypothesis.explanation_id, exp),
                (Question, Question.explanation_id, exp),
                (CalcRecord, CalcRecord.finding_id, ids),
                (InterpretationResult, InterpretationResult.finding_id, ids),
            ):
                out.append(
                    await s.scalar(select(func.count()).select_from(model).where(col.in_(keys)))  # type: ignore[arg-type]
                    or 0
                )
        return out

    await run_explain(state, sessions, deps)
    first = await counts()
    await run_explain(state, sessions, deps)
    assert await counts() == first
    assert first[0] == 1 and first[1] == 1
