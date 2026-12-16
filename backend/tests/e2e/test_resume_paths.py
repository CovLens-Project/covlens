"""The five ways out of the review stop, with the real nodes behind each (03 §2.3).

Each test says which node the run was in, which route the API chose, and which nodes ran
again. A node that ran again has a newer `started_at` in `run_steps`.
"""

import datetime as dt
import uuid
from typing import Any

from . import mockdocs as m
from .harness import Pipe
from .scenarios import PERIOD_2025, REFERENCE_2025, add_vl_documents, script_vl
from .scripted_llm import ScriptedBackend

ITEM = "availability_minimum:availability_pct:vl.margin_to_min"


def project_with_documents(pipe: Pipe, **kwargs: Any) -> uuid.UUID:
    project = pipe.make_project("VL", config_key="vl", capacity=(1400, "MW"))
    add_vl_documents(pipe, project, **kwargs)
    return project


async def first_stop(pipe: Pipe, project: uuid.UUID) -> uuid.UUID:
    run = pipe.start_run(project, period=PERIOD_2025, reference_date=REFERENCE_2025)
    await pipe.pump()
    assert pipe.status(run) == "waiting_review"
    assert await pipe.paused_at(run) == "human_review"
    return run


async def test_approve_goes_to_draft_and_stops_at_the_publish_gate(
    pipe: Pipe, backend: ScriptedBackend
) -> None:
    script_vl(backend)
    run = await first_stop(pipe, project_with_documents(pipe, model=None))
    compare_started = pipe.step_started(run, "compare")

    pipe.check_all(run)
    answer = pipe.decide(run, pipe.approve_all(run))
    assert (answer["route"], answer["status"]) == ("approve", "queued")
    assert pipe.rows("SELECT kind FROM jobs WHERE status = 'queued'") == [("run.resume",)]
    await pipe.pump()

    assert await pipe.paused_at(run) == "publish_gate"
    assert pipe.status(run) == "waiting_publish"
    assert pipe.step_started(run, "draft") > pipe.step_started(run, "human_review")
    assert pipe.step_started(run, "compare") == compare_started  # nothing was recalculated
    assert pipe.call("GET", f"/runs/{run}/report-draft")["sections"]


async def test_supplement_waits_and_resumes_at_intake_with_the_new_material(
    pipe: Pipe, backend: ScriptedBackend
) -> None:
    """CASE-2 without the approval of OUT-2025-02 (01 §6: 80.96 %), then the document arrives."""
    sensitivity = m.load_case("case2_viking_availability.json")["expected"]["sensitivities"][
        "if_OUT_02_approval_missing"
    ]
    script_vl(backend)
    project = project_with_documents(pipe, model=None, approvals=())
    run = await first_stop(pipe, project)
    first_set = pipe.scalar("SELECT current_input_set_id FROM runs WHERE id = :r", r=run)
    margin = pipe.calc(run, "vl.margin_to_min", ITEM)
    assert margin["margin_mwh"] == f"{sensitivity['headroom_to_MAT_mwh']}.00"
    assert margin["full_outage_hours"] == str(sensitivity["headroom_full_outage_hours"])
    # The target rule is read too now: 80.96 % is also under the 93.4 % target.
    assert pipe.findings(run)[ITEM]["reason_codes"] == ["MARGIN_BELOW_THRESHOLD", "BELOW_TARGET"]

    pipe.check_all(run)
    answer = pipe.decide(
        run,
        [{"action": "supplement", "reason": "MOCK approval of OUT-2025-02 is missing",
          "payload": {"requested_items": ["approval OUT-2025-02"]}}],
    )  # fmt: skip
    assert (answer["route"], answer["status"]) == ("supplement", "waiting_supplement")
    assert await pipe.pump() == []  # no resume job is queued until material is registered
    assert pipe.status(run) == "waiting_supplement"
    assert await pipe.paused_at(run) == "human_review"  # still parked at the same node

    pipe.register(
        project, "approval", "MOCK_vl_allowed_outage_specification_OUT-2025-02.pdf",
        m.approval_pdf("OUT-2025-02"), m.PDF,
    )  # fmt: skip
    assert pipe.call("POST", f"/runs/{run}:resume-after-supplement")["status"] == "queued"
    await pipe.pump()

    assert pipe.status(run) == "waiting_review"
    second_set = pipe.scalar("SELECT current_input_set_id FROM runs WHERE id = :r", r=run)
    assert second_set != first_set  # intake fixed the inputs again
    linked = pipe.rows(
        "SELECT DISTINCT previous_input_set_id FROM run_inputs WHERE input_set_id = :s",
        s=second_set,
    )
    assert linked == [(first_set,)]
    assert pipe.step_started(run, "intake") > pipe.scalar(
        "SELECT started_at FROM run_steps WHERE run_id = :r AND input_set_id = :s "
        "AND node = 'human_review'", r=run, s=first_set,
    )  # fmt: skip
    # Both rounds are kept (SR-35); the new one has the approved outage deducted.
    old = pipe.call("GET", f"/runs/{run}/findings?input_set_id={first_set}")["items"]
    assert any(f["item_key"] == ITEM for f in old)
    computed = m.load_case("case2_viking_availability.json")["expected"]["result_as_computed"]
    assert (
        pipe.calc(run, "vl.margin_to_min", ITEM)["margin_mwh"]
        == f"{computed['headroom_to_MAT_mwh']}.00"
    )
    # With the target rule read, CASE-2 gives caution (01 §6): the margin is fine, the total
    # is below the 93.4 % target.
    after = pipe.findings(run)[ITEM]
    assert (after["verdict"], after["reason_codes"]) == ("caution", ["BELOW_TARGET"])


async def test_choosing_a_version_resumes_at_intake_without_waiting(
    pipe: Pipe, backend: ScriptedBackend
) -> None:
    """Two issues valid on the same day is a conflict a person settles (03 §2.3)."""
    script_vl(backend)
    project = pipe.make_project("VL", config_key="vl", capacity=(1400, "MW"))
    old = pipe.register(
        project, "license", "MOCK_VL-03_special_conditions.pdf", m.vl_conditions(), m.PDF,
        title="MOCK Special Conditions", valid_from=dt.date(2024, 2, 7),
    )  # fmt: skip
    new = pipe.register(
        project, "license", "MOCK_VL-10_modified_special_conditions.pdf",
        m.vl_conditions(extra="Floor Start Date means a date set by the Authority."), m.PDF,
        document_id=old.document_id, valid_from=dt.date(2025, 9, 5),
    )  # fmt: skip
    run = await first_stop(pipe, project)
    first_set = pipe.scalar("SELECT current_input_set_id FROM runs WHERE id = :r", r=run)
    conflicts = pipe.requests(run, "version_conflict")
    assert len(conflicts) == 1
    offered = {o["value"] for o in conflicts[0]["options"]}
    assert offered == {str(old.version_id), str(new.version_id)}

    pipe.check_all(run)
    answer = pipe.decide(
        run,
        [{"request_id": conflicts[0]["id"], "action": "approve", "reason": "MOCK the later issue",
          "payload": {"document_version_id": str(new.version_id)}}],
    )  # fmt: skip
    # A version choice has nothing to wait for: the resume job is queued at once.
    assert (answer["route"], answer["status"]) == ("supplement", "queued")
    await pipe.pump()

    assert pipe.status(run) == "waiting_review"
    second_set = pipe.scalar("SELECT current_input_set_id FROM runs WHERE id = :r", r=run)
    assert second_set != first_set
    pinned = pipe.rows(
        "SELECT document_version_id FROM run_inputs WHERE input_set_id = :s", s=second_set
    )
    assert [row[0] for row in pinned] == [new.version_id]  # the chosen issue only
    assert pipe.requests(run, "version_conflict") == []  # settled
    assert pipe.requests(run, "rule")  # the rule can now be read from the chosen issue


async def test_reject_run_ends_the_run_without_a_report(
    pipe: Pipe, backend: ScriptedBackend
) -> None:
    script_vl(backend)
    run = await first_stop(pipe, project_with_documents(pipe, model=None))
    pipe.check_all(run)
    answer = pipe.decide(
        run, [{"action": "reject_run", "reason": "MOCK wrong period", "payload": {}}]
    )
    assert (answer["route"], answer["status"]) == ("reject_run", "queued")
    await pipe.pump()

    assert pipe.status(run) == "rejected"
    assert await pipe.paused_at(run) is None  # the graph ended
    assert pipe.rows("SELECT id FROM publications WHERE run_id = :r", r=run) == []
    assert pipe.rows("SELECT id FROM report_drafts WHERE run_id = :r", r=run) == []
    reasons = pipe.rows(
        "SELECT data FROM audit_events WHERE run_id = :r AND event = 'run_rejected'", r=run
    )
    assert [r[0]["reason"] for r in reasons] == ["MOCK wrong period"]
    # The period is free again for a new check of the same project.
    assert pipe.start_run(
        pipe.scalar("SELECT project_id FROM runs WHERE id = :r", r=run),
        period=PERIOD_2025, reference_date=REFERENCE_2025,
    ) != run  # fmt: skip
