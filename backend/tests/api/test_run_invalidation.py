"""F-04 follow-up: a new document version invalidates runs waiting for review (03 §2.3)."""

import datetime as dt
import uuid
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from covlens.api.routes.uploads import get_storage
from covlens.db.models.accounts import Project, User
from covlens.db.models.records import AuditEvent
from covlens.db.models.runs import Run, RunInput
from covlens.domain.types import Role
from covlens.storage.s3 import S3Storage

from .test_documents import CONTENT, _upload_and_register

ISET = uuid.UUID("11111111-1111-4111-8111-111111111111")
PERIOD = {"start": "2025-04-01", "end": "2026-03-31", "tz": "Europe/London"}


@pytest.fixture(autouse=True)
def _wire(app: FastAPI, storage: S3Storage, db: Session) -> Iterator[None]:
    app.dependency_overrides[get_storage] = lambda: storage
    db.execute(text("TRUNCATE jobs, runs CASCADE"))
    db.commit()
    yield
    app.dependency_overrides.clear()


def _run_on(
    db: Session, project: Project, user: User, version_id: str, status: str,
    period_start: dt.date = dt.date(2025, 4, 1),
) -> Run:  # fmt: skip
    run = Run(
        project_id=project.id, run_no=f"VL-R{uuid.uuid4().hex[:6]}", period_start=period_start,
        period_end=dt.date(2026, 3, 31), tz="UTC", reference_date=dt.date(2025, 12, 31),
        status=status, current_node="human_review", current_input_set_id=ISET,
        missing=[], requested_by=user.id,
    )  # fmt: skip
    db.add(run)
    db.commit()
    db.add(
        RunInput(
            run_id=run.id, input_set_id=ISET, role="contract",
            document_version_id=uuid.UUID(version_id), sha256="s" * 8, s3_key="k",
        )
    )  # fmt: skip
    db.commit()
    return run


def _status(db: Session, run: Run) -> str:
    db.expire_all()
    return db.get(Run, run.id).status  # type: ignore[union-attr]


def _new_version(client: TestClient, auth: dict[str, str], project: Project, doc_id: str) -> dict:  # type: ignore[type-arg]
    resp = _upload_and_register(
        client, auth, project, data=CONTENT + uuid.uuid4().bytes, document_id=doc_id,
        version_label="v2",
    )  # fmt: skip
    assert resp.status_code == 201, resp.text
    return resp.json()  # type: ignore[no-any-return]


def test_waiting_review_run_is_invalidated_with_an_audit_event(
    client: TestClient, auth: dict[str, str], project: Project, db: Session,
    users: dict[Role, User],
) -> None:  # fmt: skip
    first = _upload_and_register(client, auth, project).json()
    run = _run_on(db, project, users[Role.OPERATOR], first["id"], "waiting_review")
    second = _new_version(client, auth, project, first["document_id"])
    assert _status(db, run) == "invalidated"
    event = db.scalar(select(AuditEvent).where(AuditEvent.event == "run_invalidated"))
    assert event is not None
    assert event.run_id == run.id
    assert event.data == {
        "document_id": first["document_id"],
        "document_version_id": second["id"],
    }


def test_waiting_supplement_run_is_left_alone(
    client: TestClient, auth: dict[str, str], project: Project, db: Session,
    users: dict[Role, User],
) -> None:  # fmt: skip
    first = _upload_and_register(client, auth, project).json()
    run = _run_on(db, project, users[Role.OPERATOR], first["id"], "waiting_supplement")
    _new_version(client, auth, project, first["document_id"])
    assert _status(db, run) == "waiting_supplement"
    assert db.scalar(select(AuditEvent.id).where(AuditEvent.event == "run_invalidated")) is None


def test_version_of_another_document_does_not_touch_the_run(
    client: TestClient, auth: dict[str, str], project: Project, db: Session,
    users: dict[Role, User],
) -> None:  # fmt: skip
    used = _upload_and_register(client, auth, project).json()
    other = _upload_and_register(
        client, auth, project, data=b"MOCK other", title="MOCK Other", role="license"
    ).json()
    run = _run_on(db, project, users[Role.OPERATOR], used["id"], "waiting_review")
    resp = _upload_and_register(
        client, auth, project, data=b"MOCK other v2", document_id=other["document_id"],
        role="license", version_label="v2",
    )  # fmt: skip
    assert resp.status_code == 201, resp.text
    assert _status(db, run) == "waiting_review"


def test_decisions_on_an_invalidated_run_are_409(
    client: TestClient, auth: dict[str, str], reviewer_auth: dict[str, str], project: Project,
    db: Session, users: dict[Role, User],
) -> None:  # fmt: skip
    first = _upload_and_register(client, auth, project).json()
    run = _run_on(db, project, users[Role.OPERATOR], first["id"], "waiting_review")
    _new_version(client, auth, project, first["document_id"])
    resp = client.post(
        f"/v1/runs/{run.id}/decisions",
        json={"decisions": [{"action": "reject_run", "reason": "x", "payload": {}}]},
        headers=reviewer_auth,
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["error"]["code"] == "RUN_NOT_WAITING_REVIEW"


def test_new_intake_links_the_invalidated_run_as_parent(
    client: TestClient, auth: dict[str, str], project: Project, db: Session,
    users: dict[Role, User],
) -> None:  # fmt: skip
    first = _upload_and_register(client, auth, project).json()
    run = _run_on(db, project, users[Role.OPERATOR], first["id"], "waiting_review")
    _new_version(client, auth, project, first["document_id"])
    resp = client.post(
        "/v1/runs",
        json={"project_id": str(project.id), "period": PERIOD, "reference_date": "2025-12-31"},
        headers=auth,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["existing"] is False
    assert resp.json()["run"]["parent_run_id"] == str(run.id)
