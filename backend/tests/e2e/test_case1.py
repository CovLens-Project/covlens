"""CASE-1 (Viking Link registration): two issues of the conditions, no model, no actuals.

The reference date picks the issue in force (01 §6): VL-10 on 2025-12-31, VL-03 on 2025-06-30.
SC4 reads the same in both, so the rule approved in the first run is reused in the second
without a model call (D-32).
"""

import datetime as dt

from . import mockdocs as m
from .harness import Pipe
from .scenarios import PERIOD_2025, REFERENCE_2025, script_vl
from .scripted_llm import ScriptedBackend

ITEM = "availability_minimum:availability_pct:vl.margin_to_min"


def register_both_issues(pipe: Pipe, project):  # type: ignore[no-untyped-def]
    case = m.load_case("case1_registration.json")
    old, new = case["registered_documents"][:2]
    vl03 = pipe.register(
        project, "license", "MOCK_VL-03_special_conditions.pdf", m.vl_conditions(), m.PDF,
        title="MOCK Special Conditions", version_label=old["version"],
        valid_from=dt.date.fromisoformat(old["effective_from"]),
        valid_to=dt.date.fromisoformat(old["effective_to"]),
    )  # fmt: skip
    vl10 = pipe.register(
        project, "license", "MOCK_VL-10_modified_special_conditions.pdf",
        m.vl_conditions(extra="Floor Start Date means a date set by the Authority."), m.PDF,
        document_id=vl03.document_id, version_label=new["version"],
        valid_from=dt.date.fromisoformat(new["effective_from"]),
    )  # fmt: skip
    return vl03, vl10


async def test_case1_picks_the_issue_in_force_and_reports_missing_inputs(
    pipe: Pipe, backend: ScriptedBackend
) -> None:
    case = m.load_case("case1_registration.json")
    script_vl(backend)
    project = pipe.make_project("VL", config_key="vl", capacity=(1400, "MW"))
    vl03, vl10 = register_both_issues(pipe, project)

    run = pipe.start_run(project, period=PERIOD_2025, reference_date=REFERENCE_2025)
    await pipe.pump()
    assert pipe.status(run) == "waiting_review"

    pinned = pipe.rows("SELECT document_version_id FROM run_inputs WHERE run_id = :r", r=run)
    assert [row[0] for row in pinned] == [vl10.version_id]  # VL-10 is in force on 2025-12-31
    excluded = pipe.rows(
        "SELECT document_version_id, reason FROM run_input_exclusions WHERE run_id = :r", r=run
    )
    assert [(row[0], row[1]) for row in excluded] == [(vl03.version_id, "superseded")]
    # No model and no actuals were registered. (The CASE JSON also lists approvals; the VL
    # config makes those optional, so they are not a missing role.)
    assert pipe.scalar("SELECT missing FROM runs WHERE id = :r", r=run) == ["actuals", "model"]
    assert set(case["expected"]["missing"]) - {"approvals"} == {"fin_model", "actuals"}

    finding = pipe.findings(run)[ITEM]
    assert case["expected"]["item_status"] == "판단 불가"
    assert finding["verdict"] == "undeterminable"
    assert finding["reason_codes"] == ["MISSING_INPUT"]

    # Approve the rule and publish: a run that can decide nothing still ends as a report.
    pipe.check_all(run)
    assert pipe.decide(run, pipe.approve_all(run))["route"] == "approve"
    await pipe.pump()
    pipe.publish(run)
    await pipe.pump()
    assert pipe.status(run) == "published"
    assert {r["item_key"] for r in pipe.publication(run)["verdict_table"]} >= {ITEM}


async def test_case1_other_reference_date_picks_vl03_and_reuses_the_approved_rule(
    pipe: Pipe, backend: ScriptedBackend
) -> None:
    alt = m.load_case("case1_registration.json")["expected"]["alt_check"]
    script_vl(backend)
    project = pipe.make_project("VL", config_key="vl", capacity=(1400, "MW"))
    vl03, _ = register_both_issues(pipe, project)

    first = pipe.start_run(project, period=PERIOD_2025, reference_date=REFERENCE_2025)
    await pipe.pump()
    pipe.check_all(first)
    pipe.decide(first, pipe.approve_all(first))
    await pipe.pump()
    pipe.publish(first)
    await pipe.pump()
    assert pipe.status(first) == "published"
    extractions = backend.count("extract_rule")
    assert extractions >= 1

    second = pipe.start_run(
        project, period=("2025-04-01", alt["as_of"]), reference_date=alt["as_of"]
    )
    await pipe.pump()
    pinned = pipe.rows("SELECT document_version_id FROM run_inputs WHERE run_id = :r", r=second)
    assert [row[0] for row in pinned] == [vl03.version_id]  # VL-03 is in force on 2025-06-30
    assert backend.count("extract_rule") == extractions  # SC4 is unchanged: no model call
    rule = pipe.rows(
        "SELECT status, evidence_ids, supersedes_id FROM rule_versions WHERE run_id = :r", r=second
    )
    assert [r[0] for r in rule] == ["reused", "reused"]  # the minimum and the target
    assert all(r[2] is not None for r in rule)  # copies of the approved rules of the first run
    assert all(r[1][0].startswith(f"clause:{vl03.version_id}:") for r in rule)  # VL-03 clauses
