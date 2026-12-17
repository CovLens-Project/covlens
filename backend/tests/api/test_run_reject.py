"""F-05: end a run that waits to publish or for a supplement, without publishing (D-57)."""

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from covlens.db.models.accounts import Project, User
from covlens.db.models.records import AuditEvent
from covlens.db.models.runs import ACTIVE_RUN_STATUSES, Job, Run
from covlens.domain.types import Role, RunStatus

from .test_reports import World
from .test_runs_write import _body


def _world(db: Session, users: dict[Role, User], project: Project, status: str) -> World:
    return World(db, project, users[Role.OPERATOR], status)


def _reject(client: TestClient, headers: dict[str, str], world: World, **body: Any) -> Any:
    return client.post(f"/v1/runs/{world.run.id}:reject", json=body, headers=headers)


def _error(resp: Any, status: int, code: str) -> dict[str, Any]:
    assert resp.status_code == status, resp.text
    assert resp.json()["error"]["code"] == code
    return resp.json()["error"]["details"]  # type: ignore[no-any-return]


def test_waiting_publish_run_is_rejected_and_audited(
    client: TestClient,
    reviewer_auth: dict[str, str],
    users: dict[Role, User],
    project: Project,
    db: Session,
) -> None:
    world = _world(db, users, project, "waiting_publish")
    resp = _reject(client, reviewer_auth, world, reason="  wrong period  ")

    assert resp.status_code == 200, resp.text
    assert resp.json() == {"status": "rejected"}
    db.expire_all()
    assert db.get(Run, world.run.id).status == "rejected"  # type: ignore[union-attr]
    (event,) = db.scalars(select(AuditEvent).where(AuditEvent.event == "run_rejected")).all()
    assert event.run_id == world.run.id
    assert event.data == {"from_status": "waiting_publish", "reason": "wrong period"}
    assert db.scalars(select(Job)).all() == []


def test_waiting_supplement_run_is_rejected(
    client: TestClient,
    reviewer_auth: dict[str, str],
    users: dict[Role, User],
    project: Project,
    db: Session,
) -> None:
    world = _world(db, users, project, "waiting_supplement")
    resp = _reject(client, reviewer_auth, world, reason="no material will come")

    assert resp.status_code == 200, resp.text
    db.expire_all()
    event = db.scalar(select(AuditEvent).where(AuditEvent.event == "run_rejected"))
    assert event is not None
    assert event.data["from_status"] == "waiting_supplement"


@pytest.mark.parametrize("status", ["waiting_review", "published", "running"])
def test_other_states_are_409(
    client: TestClient,
    reviewer_auth: dict[str, str],
    users: dict[Role, User],
    project: Project,
    db: Session,
    status: str,
) -> None:
    world = _world(db, users, project, status)
    details = _error(_reject(client, reviewer_auth, world, reason="x"), 409, "RUN_NOT_CLOSABLE")

    assert details == {"status": status}
    db.expire_all()
    assert db.get(Run, world.run.id).status == status  # type: ignore[union-attr]
    assert db.scalars(select(AuditEvent).where(AuditEvent.event == "run_rejected")).all() == []


@pytest.mark.parametrize("reason", ["", "   ", "\n\t"])
def test_blank_reason_is_422(
    client: TestClient,
    reviewer_auth: dict[str, str],
    users: dict[Role, User],
    project: Project,
    db: Session,
    reason: str,
) -> None:
    world = _world(db, users, project, "waiting_publish")
    _error(_reject(client, reviewer_auth, world, reason=reason), 422, "REASON_REQUIRED")
    db.expire_all()
    assert db.get(Run, world.run.id).status == "waiting_publish"  # type: ignore[union-attr]


def test_operator_gets_403(
    client: TestClient,
    auth: dict[str, str],
    users: dict[Role, User],
    project: Project,
    db: Session,
) -> None:
    world = _world(db, users, project, "waiting_publish")
    _error(_reject(client, auth, world, reason="x"), 403, "INSUFFICIENT_ROLE")


def test_unknown_run_is_404(client: TestClient, reviewer_auth: dict[str, str]) -> None:
    resp = client.post(
        f"/v1/runs/{uuid.uuid4()}:reject", json={"reason": "x"}, headers=reviewer_auth
    )
    _error(resp, 404, "RUN_NOT_FOUND")


def test_publish_after_reject_is_409(
    client: TestClient,
    reviewer_auth: dict[str, str],
    users: dict[Role, User],
    project: Project,
    db: Session,
) -> None:
    world = _world(db, users, project, "waiting_publish")
    assert _reject(client, reviewer_auth, world, reason="x").status_code == 200
    resp = client.post(f"/v1/runs/{world.run.id}:publish", json={}, headers=reviewer_auth)
    _error(resp, 409, "RUN_NOT_WAITING_PUBLISH")


def test_same_period_creates_a_new_run_after_reject(
    client: TestClient,
    auth: dict[str, str],
    reviewer_auth: dict[str, str],
    project: Project,
    db: Session,
) -> None:
    first = client.post("/v1/runs", json=_body(project), headers=auth).json()
    run = db.get(Run, uuid.UUID(first["run"]["id"]))
    assert run is not None
    run.status = "waiting_publish"
    db.commit()
    again = client.post("/v1/runs", json=_body(project), headers=auth).json()
    assert again["existing"] is True

    resp = client.post(f"/v1/runs/{run.id}:reject", json={"reason": "x"}, headers=reviewer_auth)
    assert resp.status_code == 200, resp.text
    third = client.post("/v1/runs", json=_body(project), headers=auth)

    assert third.status_code == 201
    assert third.json()["existing"] is False
    assert third.json()["run"]["id"] != first["run"]["id"]
    assert RunStatus.REJECTED not in ACTIVE_RUN_STATUSES
