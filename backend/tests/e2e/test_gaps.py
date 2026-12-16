"""Places where the real flow once did not give what 01 §6 or 03 expect. All are closed by
D-43 (1) and (2); the tests state what should happen."""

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

ITEM = "availability_minimum:availability_pct:vl.margin_to_min"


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


async def test_case3_cross_reference_in_7_1_d_asks_for_a_person(
    pipe: Pipe, backend: ScriptedBackend
) -> None:
    script_at(backend)
    project = pipe.make_project("AT", config_key="at", capacity=(180, "MW"))
    add_at_documents(pipe, project)
    run = pipe.start_run(project, period=PERIOD_AT, reference_date=REFERENCE_AT)
    await pipe.pump()
    finding = m.load_case("case3_atsolar_cod.json")["expected"]["cross_reference_finding"]
    asked = [r for r in pipe.requests(run, "rule") if r["why"] == "cross_reference_mismatch"]
    assert len(asked) == 1, finding["location"]
    assert (
        pipe.findings(run)["cod_obligation:contract_cod:at.cod_delay_days"]["verdict"]
        == "suspected_breach"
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
