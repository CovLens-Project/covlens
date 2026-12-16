"""CASE-2 (Viking Link availability): upload, run, two reviews, an edited draft, publication.

Real: API, queue, worker handler, every graph node, S3. Fake: LLM (scripted), embedder.
One stand-in: `resolve_rules` also adds the two companion rules (`scenarios.with_companions`).
"""

from decimal import Decimal

import pytest

from covlens.graph.nodes import NodeFn

from . import mockdocs as m
from .harness import Pipe
from .scenarios import PERIOD_2025, REFERENCE_2025, add_vl_documents, script_vl, with_companions
from .scripted_llm import ScriptedBackend

ITEM = "availability_target:availability_pct:vl.margin_to_min"


@pytest.fixture
def node_overrides() -> dict[str, NodeFn]:
    return {"resolve_rules": with_companions()}


async def test_case2_runs_from_upload_to_publication(pipe: Pipe, backend: ScriptedBackend) -> None:
    case = m.load_case("case2_viking_availability.json")
    expected = case["expected"]
    script_vl(backend)
    project = pipe.make_project("VL", config_key="vl", capacity=(1400, "MW"))
    add_vl_documents(pipe, project)

    run = pipe.start_run(project, period=PERIOD_2025, reference_date=REFERENCE_2025)
    assert pipe.status(run) == "queued"
    ran = await pipe.pump()
    assert ran[-1] == "run.start"
    assert pipe.status(run) == "waiting_review"
    assert await pipe.paused_at(run) == "human_review"
    before = pipe.findings(run)[ITEM]
    compare_first = pipe.step_started(run, "compare")
    intake_first = pipe.step_started(run, "intake")

    # First stop. Every checklist row must be checked before decisions are accepted (SR-33).
    locked = pipe.decide(
        run, [{"request_id": r["id"], "action": "approve", "reason": "MOCK"} for r in
              pipe.requests(run, "rule")][:1], expect=409,
    )  # fmt: skip
    assert locked["error"]["code"] == "CHECKLIST_LOCKED"
    pipe.check_all(run)

    # The reviewer approves the mapping and the companion rule and rewrites the wording of the
    # extracted rule, so the run goes back to resolve_rules and compare (revise_rules).
    decisions = []
    for request in pipe.requests(run):
        if request["kind"] == "mapping":
            decisions.append({"request_id": request["id"], "action": "approve", "reason": "MOCK"})
        elif request["kind"] == "rule" and request["impact"]["slot_key"] == "availability_target":
            decisions.append(
                {"request_id": request["id"], "action": "revise", "reason": "MOCK wording",
                 "payload": {"consequence": "MOCK revised consequence"}}
            )  # fmt: skip
        elif request["kind"] == "rule":
            decisions.append({"request_id": request["id"], "action": "approve", "reason": "MOCK"})
    answer = pipe.decide(run, decisions)
    assert answer["route"] == "revise_rules" and answer["status"] == "queued"
    await pipe.pump()
    assert pipe.status(run) == "waiting_review"
    assert await pipe.paused_at(run) == "human_review"
    assert pipe.step_started(run, "compare") > compare_first  # recomputed
    assert pipe.step_started(run, "intake") == intake_first  # inputs were not fixed again

    # CASE-2 numbers (01 §6) come out of calc, not out of the model.
    after = pipe.findings(run)[ITEM]
    assert after["id"] == before["id"]  # the same row, recomputed
    computed = expected["result_as_computed"]
    availability = pipe.calc(run, "vl.availability", ITEM)
    best_case = expected["three_way"]["deviation"]["best_case_actual_mwh"]
    assert Decimal(availability["actual_availability_mwh"]) == best_case
    assert availability["intermediates"]["sum_io_mwh"] == str(computed["sum_io_mwh"])
    assert Decimal(availability["availability_pct"]) == Decimal(
        str(computed["availability_pct_of_mpa"])
    )
    margin = pipe.calc(run, "vl.margin_to_min", ITEM)
    assert Decimal(margin["margin_mwh"]) == computed["headroom_to_MAT_mwh"]
    assert Decimal(margin["full_outage_hours"]) == Decimal(
        str(computed["headroom_full_outage_hours"])
    )
    deviation = pipe.calc(run, "vl.model_deviation", ITEM)
    assert Decimal(deviation["deviation_mwh"]) == expected["three_way"]["deviation"]["gap_mwh"]
    assert Decimal(deviation["model_mwh"]) == expected["three_way"]["deviation"]["model_mwh"]
    assert after["verdict"] == "caution"
    assert after["reason_codes"] == ["MODEL_MISMATCH", "BELOW_TARGET"]
    assert after["flags"] == ["provisional"]
    treatment = pipe.findings(run)[f"{ITEM}/OUT-2025-03"]
    assert treatment["verdict"] == "undeterminable"
    assert "human_check" in treatment["flags"]

    # Second stop: the rewritten rule is a new, still unapproved version. Approve it.
    pipe.check_all(run)
    answer = pipe.decide(run, pipe.approve_all(run))
    assert answer["route"] == "approve"
    await pipe.pump()
    assert pipe.status(run) == "waiting_publish"
    assert await pipe.paused_at(run) == "publish_gate"

    # Publish stop: read the draft, edit one sentence, publish with a note and a follow-up.
    draft = pipe.call("GET", f"/runs/{run}/report-draft")
    assert draft["validation"]["passed"] is True
    sections = [
        {
            "key": s["key"],
            "sentences": [
                {"text": x["text"], "evidence_ids": [e["evidence_id"] for e in x["evidence"]]}
                for x in s["sentences"]
            ],
        }
        for s in draft["sections"]
    ]
    sections[0]["sentences"][0]["text"] = "모의 검토자가 고친 문장이다."
    edited = pipe.call(
        "PUT", f"/runs/{run}/report-draft", who="reviewer", body={"sections": sections}
    )
    assert edited["version"] == draft["version"] + 1 and edited["validation"]["passed"] is True
    pipe.publish(run, comment="MOCK note", follow_ups=[{"item": "MOCK ask the operator"}])
    await pipe.pump()
    assert pipe.status(run) == "published"
    assert await pipe.paused_at(run) is None

    publication = pipe.publication(run)
    keys = {row["item_key"] for row in publication["verdict_table"]}
    assert {ITEM, f"{ITEM}/OUT-2025-03"} <= keys  # the judgment table
    assert publication["cause_report"]  # the cause report
    assert publication["cause_report"][0]["sentences"][0]["text"] == "모의 검토자가 고친 문장이다."
    assert after["id"] in {w["finding_id"] for w in publication["watchlist"]}  # Watchlist
    assert publication["questionnaire"]  # question drafts
    assert publication["review_comment"] == "MOCK note"
    assert publication["published_by"] == str(pipe.users["reviewer"])
