"""F-04: checklist, review requests, decision bundles and resume after a supplement."""

import datetime as dt
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from covlens.db.models.accounts import Project, User
from covlens.db.models.documents import (
    CellMapping,
    Clause,
    Document,
    DocumentVersion,
    ModelCell,
)
from covlens.db.models.findings import CalcRecord, Finding, InterpretationResult
from covlens.db.models.records import AuditEvent
from covlens.db.models.review import ChecklistItem, ReviewDecision, ReviewRequest
from covlens.db.models.rules import RuleVersion
from covlens.db.models.runs import Job, Run
from covlens.domain.types import Role
from covlens.graph.state import ResumePayload
from covlens.ingest.clauses import clause_evidence_id

ISET = uuid.UUID("11111111-1111-4111-8111-111111111111")
OLD_ISET = uuid.UUID("22222222-2222-4222-8222-222222222222")
READINGS = [
    {"metric": "m", "comparator": ">=", "threshold": {"value": 1}, "evidence_ids": []},
    {"metric": "m", "comparator": ">=", "threshold": {"value": 2}, "evidence_ids": []},
]


class World:
    def __init__(
        self, db: Session, project: Project, user: User, status: str,
        start: dt.date = dt.date(2025, 4, 1),
    ) -> None:  # fmt: skip
        self.db = db
        self.project = project
        self.run = Run(
            project_id=project.id, run_no="VL-R1", period_start=start,
            period_end=dt.date(2026, 3, 31), tz="UTC", reference_date=dt.date(2025, 12, 31),
            status=status, current_node="human_review", current_input_set_id=ISET,
            missing=[], requested_by=user.id,
        )  # fmt: skip
        db.add(self.run)
        db.commit()

    def finding(
        self, key: str, *, checked: bool = False, rule: RuleVersion | None = None
    ) -> Finding:
        row = Finding(
            run_id=self.run.id, input_set_id=ISET, rule_version_id=rule.id if rule else None,
            item_key=key, stage=2, verdict="caution", reason_codes=[], flags=[], evidence=[],
        )  # fmt: skip
        self.db.add(row)
        self.db.commit()
        self.db.add(
            ChecklistItem(
                run_id=self.run.id, input_set_id=ISET, finding_id=row.id,
                status="agreed" if checked else "unchecked", note="ok" if checked else "",
            )
        )  # fmt: skip
        self.db.commit()
        return row

    def rule(self, slot: str = "availability_target", readings: Any = None) -> RuleVersion:
        row = RuleVersion(
            project_id=self.project.id, slot_key=slot, run_id=self.run.id, input_set_id=ISET,
            metric="availability_pct", comparator=">=", threshold={"value": 0.9},
            formula_id="f", input_refs=[], evidence_ids=[], basis_clause_hashes=[],
            status="pending_approval", author="user:test", interpretations=readings,
        )  # fmt: skip
        self.db.add(row)
        self.db.commit()
        return row

    def document(self) -> Document:
        row = Document(project_id=self.project.id, role="license", title="MOCK License")
        self.db.add(row)
        self.db.commit()
        return row

    def mapping(self) -> CellMapping:
        doc = Document(project_id=self.project.id, role="model", title="MOCK Model")
        self.db.add(doc)
        self.db.commit()
        version = DocumentVersion(
            document_id=doc.id, version_label="v1", language="en", s3_key="k",
            sha256="m" * 8, size=1, mime="application/octet-stream",
        )  # fmt: skip
        self.db.add(version)
        self.db.commit()
        cell = ModelCell(document_version_id=version.id, sheet="S", cell="A1")
        self.db.add(cell)
        self.db.commit()
        row = CellMapping(
            project_id=self.project.id, metric="availability_pct", model_cell_id=cell.id,
            status="proposed",
        )  # fmt: skip
        self.db.add(row)
        self.db.commit()
        return row

    def request(
        self, kind: str, target: uuid.UUID | None = None, *, status: str = "pending",
        options: Any = None, impact: Any = None, run: Run | None = None,
        iset: uuid.UUID = ISET,
    ) -> ReviewRequest:  # fmt: skip
        row = ReviewRequest(
            run_id=(run or self.run).id, input_set_id=iset, kind=kind, target_id=target,
            why="pending_approval", options=options, impact=impact or {}, status=status,
        )  # fmt: skip
        self.db.add(row)
        self.db.commit()
        return row


@pytest.fixture
def world(db: Session, users: dict[Role, User], project: Project) -> World:
    return World(db, project, users[Role.OPERATOR], "waiting_review")


def _decide(client: TestClient, auth: dict[str, str], run: Run, *decisions: dict[str, Any]) -> Any:
    return client.post(
        f"/v1/runs/{run.id}/decisions", json={"decisions": list(decisions)}, headers=auth
    )


def _ok(request: ReviewRequest, action: str = "approve", **payload: Any) -> dict[str, Any]:
    return {
        "request_id": str(request.id),
        "action": action,
        "reason": "checked",
        "payload": payload,
    }


def _jobs(db: Session) -> list[Job]:
    db.expire_all()
    return list(db.scalars(select(Job)))


def _error(resp: Any, status: int, code: str) -> dict[str, Any]:
    assert resp.status_code == status, resp.text
    assert resp.json()["error"]["code"] == code
    return resp.json()["error"]["details"]  # type: ignore[no-any-return]


# --- checklist --------------------------------------------------------------------------------


def test_checklist_get_orders_items_and_reports_all_checked(
    client: TestClient, auth: dict[str, str], world: World
) -> None:
    rule = world.rule()
    world.finding("zeta", checked=True)
    world.finding("availability", rule=rule)
    body = client.get(f"/v1/runs/{world.run.id}/checklist", headers=auth).json()
    assert [i["item_key"] for i in body["items"]] == ["availability", "zeta"]
    assert body["items"][0]["title"] == "가용률"
    assert body["items"][0]["status"] == "unchecked"
    assert body["items"][0]["note"] is None
    assert body["total"] == 2
    assert body["all_checked"] is False


def test_checklist_put_records_check_and_audit(
    client: TestClient, reviewer_auth: dict[str, str], users: dict[Role, User], world: World
) -> None:
    f = world.finding("availability")
    resp = client.put(
        f"/v1/runs/{world.run.id}/checklist/{f.id}",
        json={"status": "disagreed", "note": "threshold looks wrong"},
        headers=reviewer_auth,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "disagreed"
    assert body["note"] == "threshold looks wrong"
    assert body["checked_by"] == str(users[Role.REVIEWER].id)
    assert body["checked_at"] is not None
    event = world.db.scalar(select(AuditEvent).where(AuditEvent.event == "checklist_checked"))
    assert event is not None
    assert event.data == {"finding_id": str(f.id), "status": "disagreed"}
    listed = client.get(f"/v1/runs/{world.run.id}/checklist", headers=reviewer_auth).json()
    assert listed["all_checked"] is True


@pytest.mark.parametrize("note", ["", "   \n\t"])
def test_checklist_put_blank_note_is_422(
    client: TestClient, reviewer_auth: dict[str, str], world: World, note: str
) -> None:
    f = world.finding("availability")
    resp = client.put(
        f"/v1/runs/{world.run.id}/checklist/{f.id}",
        json={"status": "agreed", "note": note},
        headers=reviewer_auth,
    )
    assert resp.status_code == 422


def test_checklist_put_needs_reviewer(
    client: TestClient, auth: dict[str, str], world: World
) -> None:
    f = world.finding("availability")
    resp = client.put(
        f"/v1/runs/{world.run.id}/checklist/{f.id}",
        json={"status": "agreed", "note": "ok"},
        headers=auth,
    )
    assert resp.status_code == 403


def test_checklist_put_requires_waiting_review(
    client: TestClient, reviewer_auth: dict[str, str], db: Session,
    users: dict[Role, User], project: Project,
) -> None:  # fmt: skip
    other = World(db, project, users[Role.OPERATOR], "running")
    f = other.finding("availability")
    resp = client.put(
        f"/v1/runs/{other.run.id}/checklist/{f.id}",
        json={"status": "agreed", "note": "ok"},
        headers=reviewer_auth,
    )
    _error(resp, 409, "RUN_NOT_WAITING_REVIEW")


def test_checklist_put_unknown_finding_is_404(
    client: TestClient, reviewer_auth: dict[str, str], world: World
) -> None:
    resp = client.put(
        f"/v1/runs/{world.run.id}/checklist/{uuid.uuid4()}",
        json={"status": "agreed", "note": "ok"},
        headers=reviewer_auth,
    )
    _error(resp, 404, "CHECKLIST_ITEM_NOT_FOUND")


# --- review -----------------------------------------------------------------------------------


def test_review_locked_until_every_item_is_checked(
    client: TestClient, reviewer_auth: dict[str, str], world: World
) -> None:
    a = world.finding("a")
    b = world.finding("b")
    url = f"/v1/runs/{world.run.id}/review"
    assert client.get(url, headers=reviewer_auth).json()["locked"] is True
    for f in (a, b):
        client.put(
            f"/v1/runs/{world.run.id}/checklist/{f.id}",
            json={"status": "agreed", "note": "ok"},
            headers=reviewer_auth,
        )
    assert client.get(url, headers=reviewer_auth).json()["locked"] is False


def test_review_without_checklist_items_is_not_locked(
    client: TestClient, auth: dict[str, str], world: World
) -> None:
    assert client.get(f"/v1/runs/{world.run.id}/review", headers=auth).json()["locked"] is False


def test_review_lists_interpretation_preview_and_titles_only_current_round(
    client: TestClient, auth: dict[str, str], world: World
) -> None:
    rule = world.rule(readings=READINGS)
    finding = world.finding("availability", rule=rule)
    calc = CalcRecord(
        finding_id=finding.id, formula_id="f", formula_version="1", inputs={},
        intermediates={}, result={"value": 0.87},
    )  # fmt: skip
    world.db.add(calc)
    world.db.commit()
    for label, verdict in (("A", "normal"), ("B", "caution")):
        world.db.add(
            InterpretationResult(
                finding_id=finding.id, label=label, description="d", verdict=verdict,
                calc_record_id=calc.id,
            )
        )  # fmt: skip
    world.db.commit()
    world.request(
        "interpretation", rule.id, impact={"slot_key": rule.slot_key, "evidence_ids": []},
        options=[
            {"value": "0", "label": "A", "preview": {"description": "first"}},
            {"value": "1", "label": "B", "preview": {"description": "second"}},
        ],
    )  # fmt: skip
    world.request("rule", rule.id, iset=OLD_ISET)  # an earlier round is not shown
    body = client.get(f"/v1/runs/{world.run.id}/review", headers=auth).json()
    assert len(body["requests"]) == 1
    req = body["requests"][0]
    assert req["kind"] == "interpretation"
    assert req["target_id"] == str(rule.id)
    assert req["title"]  # slot or clause-type name from the project profile
    assert req["status"] == "pending"
    a, b = req["options"]
    assert a["preview"]["description"] == "first"
    assert a["preview"]["results"] == [
        {"item_key": "availability", "verdict": "normal", "result": {"value": 0.87}}
    ]
    assert b["preview"]["results"][0]["verdict"] == "caution"


def test_review_version_conflict_options_and_rule_evidence(
    client: TestClient, auth: dict[str, str], world: World
) -> None:
    doc = Document(project_id=world.project.id, role="license", title="MOCK License")
    world.db.add(doc)
    world.db.commit()
    versions = []
    for label in ("v1", "v2"):
        v = DocumentVersion(
            document_id=doc.id, version_label=label, language="en", s3_key="k",
            sha256=label * 8, size=1, mime="application/pdf",
        )  # fmt: skip
        world.db.add(v)
        versions.append(v)
    world.db.commit()
    world.db.add(
        Clause(
            document_version_id=versions[0].id, clause_no="SC4", text="MOCK clause text",
            text_hash="h", language="en", page_from=3,
        )
    )  # fmt: skip
    world.db.commit()
    options = [{"value": str(v.id), "label": v.version_label, "preview": {}} for v in versions]
    world.request("version_conflict", doc.id, options=options)
    rule = world.rule()
    evidence_id = clause_evidence_id(versions[0].id, "SC4")
    world.request(
        "rule", rule.id, impact={"slot_key": rule.slot_key, "evidence_ids": [evidence_id]}
    )
    reqs = {
        r["kind"]: r
        for r in client.get(f"/v1/runs/{world.run.id}/review", headers=auth).json()["requests"]
    }
    conflict = reqs["version_conflict"]
    assert conflict["title"] == "MOCK License"
    assert [o["value"] for o in conflict["options"]] == [str(v.id) for v in versions]
    ev = reqs["rule"]["evidence"]
    assert ev[0]["clause_no"] == "SC4"
    assert ev[0]["excerpt"] == "MOCK clause text"


# --- decisions: validation --------------------------------------------------------------------


def test_decision_blank_reason_is_422(
    client: TestClient, reviewer_auth: dict[str, str], world: World
) -> None:
    req = world.request("rule", world.rule().id)
    for reason in ("", "  \t"):
        resp = _decide(
            client, reviewer_auth, world.run,
            {"request_id": str(req.id), "action": "approve", "reason": reason},
        )  # fmt: skip
        assert resp.status_code == 422
    assert _jobs(world.db) == []


def test_decisions_locked_checklist_is_409(
    client: TestClient, reviewer_auth: dict[str, str], world: World
) -> None:
    world.finding("a")
    req = world.request("rule", world.rule().id)
    _error(_decide(client, reviewer_auth, world.run, _ok(req)), 409, "CHECKLIST_LOCKED")
    assert _jobs(world.db) == []


def test_decisions_need_waiting_review(
    client: TestClient, reviewer_auth: dict[str, str], db: Session,
    users: dict[Role, User], project: Project,
) -> None:  # fmt: skip
    other = World(db, project, users[Role.OPERATOR], "running")
    req = other.request("rule", other.rule().id)
    _error(_decide(client, reviewer_auth, other.run, _ok(req)), 409, "RUN_NOT_WAITING_REVIEW")


def test_decisions_unknown_run_is_404(client: TestClient, reviewer_auth: dict[str, str]) -> None:
    resp = client.post(
        f"/v1/runs/{uuid.uuid4()}/decisions",
        json={"decisions": [{"action": "reject_run", "reason": "x"}]},
        headers=reviewer_auth,
    )
    assert resp.status_code == 404


def test_decisions_need_reviewer(client: TestClient, auth: dict[str, str], world: World) -> None:
    resp = _decide(client, auth, world.run, {"action": "reject_run", "reason": "x"})
    assert resp.status_code == 403


def test_decision_on_another_runs_request_is_422(
    client: TestClient, reviewer_auth: dict[str, str], db: Session,
    users: dict[Role, User], project: Project, world: World,
) -> None:  # fmt: skip
    other = World(db, project, users[Role.OPERATOR], "waiting_review", dt.date(2024, 4, 1))
    foreign = other.request("rule", other.rule().id)
    details = _error(
        _decide(client, reviewer_auth, world.run, _ok(foreign)), 422, "INVALID_DECISION"
    )
    assert details == {"index": 0, "reason": "request_not_in_run"}


def test_decision_on_decided_or_old_round_request_is_422(
    client: TestClient, reviewer_auth: dict[str, str], world: World
) -> None:
    rule = world.rule()
    done = world.request("rule", rule.id, status="approved")
    old = world.request("rule", rule.id, iset=OLD_ISET)
    assert (
        _error(_decide(client, reviewer_auth, world.run, _ok(done)), 422, "INVALID_DECISION")[
            "reason"
        ]
        == "request_already_decided"
    )
    assert (
        _error(_decide(client, reviewer_auth, world.run, _ok(old)), 422, "INVALID_DECISION")[
            "reason"
        ]
        == "request_not_in_current_round"
    )


@pytest.mark.parametrize(
    ("kind", "action"),
    [
        ("mapping", "revise"),
        ("missing_type", "reject"),
        ("version_conflict", "reject"),
        ("version_conflict", "revise"),
        ("interpretation", "approve_missing_payload"),
    ],
)
def test_decision_combination_not_allowed_is_422(
    client: TestClient, reviewer_auth: dict[str, str], world: World, kind: str, action: str
) -> None:
    targets = {
        "mapping": world.mapping,
        "version_conflict": world.document,
        "interpretation": world.rule,
    }
    req = world.request(kind, targets[kind]().id if kind in targets else None)
    if action == "approve_missing_payload":
        # approving a reading without choosing one is refused (payload check)
        decision = _ok(req)
        reason = "interpretation_missing"
    else:
        decision = _ok(req, action, threshold={"value": 1})
        reason = "action_not_allowed_for_kind"
    assert (
        _error(_decide(client, reviewer_auth, world.run, decision), 422, "INVALID_DECISION")[
            "reason"
        ]
        == reason
    )


def test_decision_payload_checks_are_422(
    client: TestClient, reviewer_auth: dict[str, str], world: World
) -> None:
    rule = world.rule(readings=READINGS)
    interp = world.request("interpretation", rule.id)
    plain = world.request("rule", rule.id)
    v = uuid.uuid4()
    conflict = world.request(
        "version_conflict", world.document().id, options=[{"value": str(v), "label": "v1"}]
    )
    cases = [
        (_ok(interp, interpretation="C"), "interpretation_out_of_range"),
        (_ok(interp, interpretation="2"), "interpretation_out_of_range"),
        (_ok(conflict, document_version_id=str(uuid.uuid4())), "document_version_not_offered"),
        (_ok(conflict), "document_version_not_offered"),
        (_ok(plain, "revise"), "revise_payload_empty"),
        (_ok(plain, "revise", bogus=1), "revise_payload_invalid"),
        (
            {"action": "supplement", "reason": "x", "payload": {"requested_items": "model"}},
            "requested_items_invalid",
        ),
    ]
    for decision, reason in cases:
        assert (
            _error(_decide(client, reviewer_auth, world.run, decision), 422, "INVALID_DECISION")[
                "reason"
            ]
            == reason
        )
    assert _jobs(world.db) == []


def test_two_decisions_on_one_request_is_422(
    client: TestClient, reviewer_auth: dict[str, str], world: World
) -> None:
    req = world.request("rule", world.rule().id)
    details = _error(
        _decide(client, reviewer_auth, world.run, _ok(req), _ok(req, "reject")),
        422,
        "INVALID_DECISION",
    )
    assert details == {"index": 1, "reason": "request_decided_twice"}
    assert world.db.scalar(select(ReviewDecision.id)) is None


def test_decision_target_missing_or_foreign_is_422(
    client: TestClient, reviewer_auth: dict[str, str], db: Session, world: World
) -> None:
    other_project = Project(code="OT", name="MOCK Other", language="en", config_key="ot")
    db.add(other_project)
    db.commit()
    foreign_rule = RuleVersion(
        project_id=other_project.id, slot_key="s", run_id=world.run.id, input_set_id=ISET,
        metric="m", comparator=">=", threshold={"value": 1}, formula_id="f", input_refs=[],
        evidence_ids=[], basis_clause_hashes=[], status="pending_approval", author="user:t",
    )  # fmt: skip
    db.add(foreign_rule)
    db.commit()
    missing = uuid.uuid4()
    requests = [
        world.request("rule", missing),
        world.request("rule", foreign_rule.id),
        world.request("interpretation", missing),
        world.request("mapping", missing),
        world.request("version_conflict", missing),
        world.request("rule", None),
    ]
    for req in requests:
        details = _error(
            _decide(client, reviewer_auth, world.run, _ok(req)), 422, "INVALID_DECISION"
        )
        assert details == {"index": 0, "reason": "target_not_found"}
    assert _jobs(world.db) == []


# --- decisions: routes ------------------------------------------------------------------------


def _single_job(db: Session) -> Job:
    jobs = _jobs(db)
    assert len(jobs) == 1
    return jobs[0]


def test_approve_all_queues_one_resume_job(
    client: TestClient, reviewer_auth: dict[str, str], users: dict[Role, User], world: World
) -> None:
    rule = world.rule()
    r1 = world.request("rule", rule.id)
    r2 = world.request("mapping", world.mapping().id)
    r3 = world.request("rule", world.rule("other").id)
    resp = _decide(client, reviewer_auth, world.run, _ok(r1), _ok(r2), _ok(r3))
    assert resp.status_code == 202, resp.text
    assert resp.json() == {"route": "approve", "status": "queued"}
    job = _single_job(world.db)
    assert job.kind == "run.resume"
    assert job.run_id == world.run.id
    payload = ResumePayload.model_validate({k: v for k, v in job.payload.items() if k != "run_id"})
    assert job.payload["run_id"] == str(world.run.id)
    assert payload.route == "approve"
    assert payload.reviewer_id == users[Role.REVIEWER].id
    rows = world.db.scalars(select(ReviewDecision)).all()
    assert {r.id for r in rows} == set(payload.decision_ids)
    assert all(r.reviewer_id == users[Role.REVIEWER].id for r in rows)
    world.db.refresh(world.run)
    assert world.run.status == "queued"
    event = world.db.scalar(select(AuditEvent).where(AuditEvent.event == "review_submitted"))
    assert event is not None
    assert event.data["route"] == "approve"
    assert "checked" not in str(event.data)  # reasons stay in review_decisions


def test_confirming_a_run_with_no_requests_queues_the_resume(
    client: TestClient, reviewer_auth: dict[str, str], users: dict[Role, User], world: World
) -> None:
    """F-04: the gate stopped for a non-normal verdict; there is no request to approve."""
    world.finding("a", checked=True)
    resp = _decide(client, reviewer_auth, world.run, {"action": "approve", "reason": "ok"})
    assert resp.status_code == 202, resp.text
    assert resp.json() == {"route": "approve", "status": "queued"}
    job = _single_job(world.db)
    assert job.payload["route"] == "approve"
    row = world.db.scalar(select(ReviewDecision))
    assert row is not None and row.request_id is None and row.action == "approve"
    assert row.reviewer_id == users[Role.REVIEWER].id
    assert job.payload["decision_ids"] == [str(row.id)]


def test_confirming_a_run_with_pending_requests_is_422(
    client: TestClient, reviewer_auth: dict[str, str], world: World
) -> None:
    world.request("rule", world.rule().id)
    resp = _decide(client, reviewer_auth, world.run, {"action": "approve", "reason": "ok"})
    assert _error(resp, 422, "INVALID_DECISION")["reason"] == "pending_requests_remain"
    assert _jobs(world.db) == []


def test_confirming_a_run_ignores_decided_requests_and_old_rounds(
    client: TestClient, reviewer_auth: dict[str, str], world: World
) -> None:
    world.request("rule", world.rule().id, status="approved")
    world.request("rule", world.rule("old").id, iset=OLD_ISET)
    resp = _decide(client, reviewer_auth, world.run, {"action": "approve", "reason": "ok"})
    assert resp.status_code == 202, resp.text


def test_confirming_a_run_next_to_other_decisions_is_422(
    client: TestClient, reviewer_auth: dict[str, str], world: World
) -> None:
    req = world.request("rule", world.rule().id)
    resp = _decide(
        client, reviewer_auth, world.run, _ok(req), {"action": "approve", "reason": "ok"}
    )
    assert _error(resp, 422, "INVALID_DECISION")["reason"] == "run_confirmation_not_alone"
    assert _jobs(world.db) == []


def test_confirming_a_run_needs_a_reason(
    client: TestClient, reviewer_auth: dict[str, str], world: World
) -> None:
    for body in ({"action": "approve", "reason": "  "}, {"action": "approve", "reason": ""}):
        assert _decide(client, reviewer_auth, world.run, body).status_code == 422
    assert _jobs(world.db) == []


def test_rejecting_a_rule_recalculates_its_items(
    client: TestClient, reviewer_auth: dict[str, str], world: World
) -> None:
    # 07 D-07: a rejected rule makes the items that use it undeterminable, which compare writes.
    r1 = world.request("rule", world.rule().id)
    resp = _decide(client, reviewer_auth, world.run, _ok(r1, "reject"))
    assert resp.status_code == 202, resp.text
    assert resp.json() == {"route": "revise_rules", "status": "queued"}


def test_revise_routes_to_revise_rules(
    client: TestClient, reviewer_auth: dict[str, str], world: World
) -> None:
    req = world.request("rule", world.rule().id)
    resp = _decide(client, reviewer_auth, world.run, _ok(req, "revise", threshold={"value": 0.95}))
    assert resp.json()["route"] == "revise_rules"
    assert _single_job(world.db).payload["route"] == "revise_rules"


def test_missing_type_approve_is_allowed_and_keeps_the_approve_route(
    client: TestClient, reviewer_auth: dict[str, str], world: World
) -> None:
    """ "No such clause in these documents" (D-43 (4)): nothing is recalculated."""
    req = world.request("missing_type", None)
    resp = _decide(client, reviewer_auth, world.run, _ok(req))
    assert resp.status_code == 202, resp.text
    assert resp.json() == {"route": "approve", "status": "queued"}


def test_mapping_reject_routes_to_revise_rules(
    client: TestClient, reviewer_auth: dict[str, str], world: World
) -> None:
    """Items that used the proposed value must be recalculated without it (D-43 (1))."""
    req = world.request("mapping", world.mapping().id)
    resp = _decide(client, reviewer_auth, world.run, _ok(req, "reject"))
    assert resp.status_code == 202, resp.text
    assert resp.json()["route"] == "revise_rules"
    assert _single_job(world.db).payload["route"] == "revise_rules"


@pytest.mark.parametrize("choice", ["A", "1"])
def test_interpretation_approve_routes_to_revise_rules(
    client: TestClient, reviewer_auth: dict[str, str], world: World, choice: str
) -> None:
    req = world.request("interpretation", world.rule(readings=READINGS).id)
    resp = _decide(client, reviewer_auth, world.run, _ok(req, interpretation=choice))
    assert resp.status_code == 202, resp.text
    assert resp.json()["route"] == "revise_rules"
    assert _single_job(world.db).payload["route"] == "revise_rules"


def test_version_choice_resumes_with_supplement_route(
    client: TestClient, reviewer_auth: dict[str, str], world: World
) -> None:
    v = uuid.uuid4()
    req = world.request(
        "version_conflict", world.document().id, options=[{"value": str(v), "label": "v1"}]
    )
    resp = _decide(client, reviewer_auth, world.run, _ok(req, document_version_id=str(v)))
    assert resp.json() == {"route": "supplement", "status": "queued"}
    assert _single_job(world.db).payload["route"] == "supplement"


def test_general_supplement_waits_without_a_job(
    client: TestClient, reviewer_auth: dict[str, str], world: World
) -> None:
    v = uuid.uuid4()
    conflict = world.request(
        "version_conflict", world.document().id, options=[{"value": str(v), "label": "v1"}]
    )
    resp = _decide(
        client, reviewer_auth, world.run,
        {
            "action": "supplement",
            "reason": "need new model",
            "payload": {"requested_items": ["model"]},
        },
        _ok(conflict, document_version_id=str(v)),
    )  # fmt: skip
    assert resp.status_code == 202, resp.text
    assert resp.json() == {"route": "supplement", "status": "waiting_supplement"}
    assert _jobs(world.db) == []
    world.db.refresh(world.run)
    assert world.run.status == "waiting_supplement"


def test_reject_run_wins_over_everything(
    client: TestClient, reviewer_auth: dict[str, str], world: World
) -> None:
    req = world.request("rule", world.rule().id)
    resp = _decide(
        client, reviewer_auth, world.run,
        {"action": "supplement", "reason": "x"},
        {"action": "reject_run", "reason": "unusable"},
        _ok(req, "revise", period="Q1"),
    )  # fmt: skip
    assert resp.json() == {"route": "reject_run", "status": "queued"}
    assert _single_job(world.db).payload["route"] == "reject_run"


def test_second_submission_is_409(
    client: TestClient, reviewer_auth: dict[str, str], world: World
) -> None:
    req = world.request("rule", world.rule().id)
    assert _decide(client, reviewer_auth, world.run, _ok(req)).status_code == 202
    _error(_decide(client, reviewer_auth, world.run, _ok(req)), 409, "RUN_NOT_WAITING_REVIEW")
    assert len(_jobs(world.db)) == 1


# --- resume after supplement ------------------------------------------------------------------


def _resume(client: TestClient, auth: dict[str, str], run: Run) -> Any:
    return client.post(f"/v1/runs/{run.id}:resume-after-supplement", headers=auth)


class _Ghost:
    id = uuid.uuid4()


def test_resume_after_supplement_requires_waiting_supplement(
    client: TestClient, auth: dict[str, str], world: World
) -> None:
    _error(_resume(client, auth, world.run), 409, "RUN_NOT_WAITING_SUPPLEMENT")
    assert _resume(client, auth, _Ghost()).status_code == 404  # type: ignore[arg-type]


def test_resume_after_supplement_queues_the_submitted_decisions_once(
    client: TestClient, auth: dict[str, str], reviewer_auth: dict[str, str],
    users: dict[Role, User], world: World,
) -> None:  # fmt: skip
    resp = _decide(
        client, reviewer_auth, world.run,
        {"action": "supplement", "reason": "need data", "payload": {"requested_items": ["a"]}},
    )  # fmt: skip
    assert resp.json()["status"] == "waiting_supplement"
    decision_ids = {str(i) for i in world.db.scalars(select(ReviewDecision.id))}

    resumed = _resume(client, auth, world.run)
    assert resumed.status_code == 200, resumed.text
    assert resumed.json() == {"status": "queued"}
    job = _single_job(world.db)
    payload = ResumePayload.model_validate({k: v for k, v in job.payload.items() if k != "run_id"})
    assert payload.route == "supplement"
    assert {str(i) for i in payload.decision_ids} == decision_ids
    assert payload.reviewer_id == users[Role.REVIEWER].id
    world.db.refresh(world.run)
    assert world.run.status == "queued"
    _error(_resume(client, auth, world.run), 409, "RUN_NOT_WAITING_SUPPLEMENT")
    assert len(_jobs(world.db)) == 1
