"""Places where the real flow does not give what 01 §6 or 03 expect. Each test states what
should happen and is a strict xfail: it flips to an error the day the gap is closed, so the
marker cannot go stale. Reasons are in the report of the end-to-end task (D-43 proposals)."""

import pytest

from . import mockdocs as m
from .harness import Pipe
from .scenarios import (
    PERIOD_2025,
    PERIOD_AT,
    REFERENCE_2025,
    REFERENCE_AT,
    add_at_documents,
    add_vl_documents,
    script_at,
    script_vl,
)
from .scripted_llm import ScriptedBackend

ITEM = "availability_target:availability_pct:vl.margin_to_min"


@pytest.mark.xfail(
    strict=True,
    reason="VL has one slot and resolve_rules makes one rule per slot, so the three rules of "
    "the CASE-2 item (minimum, target gap, model deviation) cannot come out of the real node",
)
async def test_resolve_rules_makes_the_three_rules_of_the_case2_item(
    pipe: Pipe, backend: ScriptedBackend
) -> None:
    script_vl(backend)
    project = pipe.make_project("VL", config_key="vl", capacity=(1400, "MW"))
    add_vl_documents(pipe, project)
    run = pipe.start_run(project, period=PERIOD_2025, reference_date=REFERENCE_2025)
    await pipe.pump()
    formulas = {
        r[0] for r in pipe.rows("SELECT formula_id FROM rule_versions WHERE run_id = :r", r=run)
    }
    assert {"vl.margin_to_min", "vl.target_gap", "vl.model_deviation"} <= formulas


@pytest.mark.xfail(
    strict=True,
    reason="the LLM `check_xref` step has no caller (B-03 note), so no cross-reference mismatch "
    "reaches the graph and CASE-3's 7.1(d) never becomes a review request",
)
async def test_case3_cross_reference_in_7_1_d_asks_for_a_person(
    pipe: Pipe, backend: ScriptedBackend
) -> None:
    script_at(backend)
    project = pipe.make_project("AT", config_key="at", capacity=(180, "MW"))
    add_at_documents(pipe, project)
    run = pipe.start_run(project, period=PERIOD_AT, reference_date=REFERENCE_AT)
    await pipe.pump()
    finding = m.load_case("case3_atsolar_cod.json")["expected"]["cross_reference_finding"]
    asked = [
        r for r in pipe.requests(run, "interpretation") if r["why"] == "cross_reference_mismatch"
    ]
    assert len(asked) == 1, finding["location"]
    assert (
        pipe.findings(run)["cod_obligation:contract_cod:at.cod_delay_days"]["verdict"]
        == "suspected_breach"
    )


@pytest.mark.xfail(
    strict=True,
    reason="the five always-extract clause types give five undeterminable `slot:` findings in "
    "every run that does not contain them, so no run is 'all normal' and auto publish is "
    "unreachable with the real clause type list",
)
async def test_an_all_normal_run_publishes_by_itself_with_the_real_clause_types(
    pipe: Pipe, backend: ScriptedBackend
) -> None:
    script_vl(backend)
    project = pipe.make_project("VL", config_key="vl", capacity=(1400, "MW"), auto_publish=True)
    add_vl_documents(pipe, project, model=None, outages=["OUT-2025-01"], approvals=(), notices=())
    first = pipe.start_run(project, period=PERIOD_2025, reference_date=REFERENCE_2025)
    await pipe.pump()
    pipe.check_all(first)
    pipe.decide(first, pipe.approve_all(first))
    await pipe.pump()
    pipe.publish(first)
    await pipe.pump()
    second = pipe.start_run(project, period=PERIOD_2025, reference_date="2026-03-31")
    await pipe.pump()
    assert pipe.status(second) == "published"
