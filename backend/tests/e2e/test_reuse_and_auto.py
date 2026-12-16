"""Rules approved in one run are reused by the next without a model call (D-32), and a run
that needs no person goes from intake to publication on its own (03 §2.2, AC-10)."""

import pytest

from covlens.domain.config import ClauseTypes, load_clause_types

from . import mockdocs as m
from .harness import Pipe
from .scenarios import PERIOD_2025, REFERENCE_2025, add_vl_documents, script_vl
from .scripted_llm import ScriptedBackend

ITEM = "availability_target:availability_pct:vl.margin_to_min"


async def approve_and_publish(pipe: Pipe, run) -> None:  # type: ignore[no-untyped-def]
    pipe.check_all(run)
    assert pipe.decide(run, pipe.approve_all(run))["route"] == "approve"
    await pipe.pump()
    pipe.publish(run)
    await pipe.pump()
    assert pipe.status(run) == "published"


async def test_next_period_reuses_the_approved_rule_without_a_model_call(
    pipe: Pipe, backend: ScriptedBackend
) -> None:
    script_vl(backend)
    project = pipe.make_project("VL", config_key="vl", capacity=(1400, "MW"))
    add_vl_documents(pipe, project, model=None, approvals=(), notices=())
    first = pipe.start_run(project, period=PERIOD_2025, reference_date=REFERENCE_2025)
    await pipe.pump()
    assert pipe.rows("SELECT status FROM rule_versions WHERE run_id = :r", r=first) == [
        ("pending_approval",)
    ]
    await approve_and_publish(pipe, first)
    extractions = backend.count("extract_rule")
    assert extractions == 1
    approved = pipe.scalar("SELECT id FROM rule_versions WHERE run_id = :r", r=first)

    second = pipe.start_run(
        project, period=("2026-04-01", "2027-03-31"), reference_date="2026-06-30"
    )
    await pipe.pump()
    assert backend.count("extract_rule") == extractions  # not asked again
    assert backend.count("extract_rule_escalated") == 0
    rule = pipe.rows(
        "SELECT status, supersedes_id, slot_key FROM rule_versions WHERE run_id = :r", r=second
    )
    assert rule == [("reused", approved, "availability_target")]
    # Reuse is not approval again: the approval of the first run is the only one.
    assert pipe.scalar("SELECT count(*) FROM approvals WHERE target_kind = 'rule'") == 1
    assert "pending_approval" not in pipe.findings(second)[ITEM]["flags"]
    # The project does not publish by itself, so a person still looks (auto publish is off).
    assert pipe.status(second) == "waiting_review"


@pytest.fixture
def no_always_extract(monkeypatch: pytest.MonkeyPatch) -> None:
    """A project config with no always-extract clause type. See test_gaps.py: with the real
    list five empty slots make five undeterminable findings in every run, so no run can be
    "all normal"."""
    real = load_clause_types()
    plain = ClauseTypes(types=[t.model_copy(update={"always_extract": False}) for t in real.types])
    monkeypatch.setattr("covlens.graph.nodes.resolve_rules.load_clause_types", lambda: plain)


async def test_a_second_all_normal_run_publishes_by_itself(
    pipe: Pipe, backend: ScriptedBackend, no_always_extract: None
) -> None:
    """MOCK variant of CASE-2 (only OUT-2025-01): the first run is reviewed because its rule is
    new; the second finds the approved rule, a normal verdict, and the project's auto publish."""
    variant = m.load_case("mock_variant_case2_all_normal.json")["expected"]
    script_vl(backend)
    project = pipe.make_project("VL", config_key="vl", capacity=(1400, "MW"), auto_publish=True)
    add_vl_documents(pipe, project, model=None, outages=["OUT-2025-01"], approvals=(), notices=())

    first = pipe.start_run(project, period=PERIOD_2025, reference_date=REFERENCE_2025)
    await pipe.pump()
    assert await pipe.paused_at(first) == "human_review"  # a new rule needs a person
    await approve_and_publish(pipe, first)

    second = pipe.start_run(project, period=PERIOD_2025, reference_date="2026-03-31")
    ran = await pipe.pump()
    assert ran == ["run.start"]  # one job took it from intake to publication
    assert pipe.status(second) == "published"
    assert await pipe.paused_at(second) is None
    finding = pipe.findings(second)[ITEM]
    assert (finding["verdict"], finding["reason_codes"], finding["flags"]) == ("normal", [], [])
    availability = pipe.calc(second, "vl.availability", ITEM)
    assert availability["availability_pct"] == str(variant["availability_pct_of_mpa"])
    assert availability["actual_availability_mwh"] == str(variant["actual_availability_mwh"])
    margin = pipe.calc(second, "vl.margin_to_min", ITEM)
    assert margin["margin_mwh"] == f"{variant['headroom_to_MAT_mwh']}.00"

    publication = pipe.publication(second)
    assert publication["published_by"] == "auto"
    assert publication["verdict_table"] and publication["cause_report"]
    # Neither stop was opened: no review request, no decision, no waiting step.
    assert pipe.rows("SELECT id FROM review_requests WHERE run_id = :r", r=second) == []
    assert pipe.rows("SELECT id FROM review_decisions WHERE run_id = :r", r=second) == []
    steps = {r[0]: r[1] for r in pipe.rows(
        "SELECT node, status FROM run_steps WHERE run_id = :r", r=second)}  # fmt: skip
    assert "human_review" not in steps and steps["publish"] == "done"
    assert steps["publish_gate"] == "done"
