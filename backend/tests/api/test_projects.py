"""F-02: GET /projects and GET /projects/{pid}."""

import datetime as dt
import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from covlens.db.models.accounts import Project, User
from covlens.db.models.documents import Document
from covlens.db.models.runs import Run, RunStep
from covlens.domain.types import Role


def _run(
    db: Session, project: Project, user: User, run_no: str, created: dt.datetime, status: str
) -> Run:
    run = Run(
        project_id=project.id,
        run_no=run_no,
        mode="mock",
        apply_mock_defaults=True,
        period_start=dt.date(2025, 4, 1),
        period_end=dt.date(2026, 3, 31),
        tz="UTC",
        reference_date=dt.date(2025, 12, 31),
        status=status,
        missing=[],
        requested_by=user.id,
        created_at=created,
    )
    db.add(run)
    db.commit()
    return run


def test_projects_list_and_detail(
    client: TestClient,
    auth: dict[str, str],
    project: Project,
    users: dict[Role, User],
    db: Session,
) -> None:
    other = Project(code="AT", name="Atlantic", language="es", config_key="at")
    db.add(other)
    db.commit()
    old = _run(
        db,
        project,
        users[Role.OPERATOR],
        "VL-R1",
        dt.datetime(2025, 1, 1, tzinfo=dt.UTC),
        "published",
    )
    new = _run(
        db,
        project,
        users[Role.OPERATOR],
        "VL-R2",
        dt.datetime(2025, 2, 1, tzinfo=dt.UTC),
        "waiting_review",
    )
    touched = dt.datetime(2025, 3, 1, tzinfo=dt.UTC)
    db.add(
        RunStep(
            run_id=new.id,
            input_set_id=uuid.uuid4(),
            node="intake",
            stage=1,
            status="done",
            ended_at=touched,
        )
    )
    db.add(Document(project_id=project.id, role="contract", folder="f", title="MOCK doc"))
    db.commit()
    assert old.id != new.id

    listed = client.get("/v1/projects", headers=auth).json()
    assert listed["total"] == 2
    assert [p["code"] for p in listed["items"]] == ["AT", "VL"]
    assert listed["items"][0]["latest_run"] is None
    latest = listed["items"][1]["latest_run"]
    assert latest["run_no"] == "VL-R2"
    assert latest["is_mock"] is True
    assert latest["updated_at"].startswith("2025-03-01")

    detail = client.get(f"/v1/projects/{project.id}", headers=auth).json()
    assert detail["code"] == "VL"
    assert detail["document_count"] == 1
    assert detail["auto_publish"] is False
    assert detail["latest_run"]["run_no"] == "VL-R2"


def test_unknown_project_is_404_in_error_shape(client: TestClient, auth: dict[str, str]) -> None:
    resp = client.get(f"/v1/projects/{uuid.uuid4()}", headers=auth)
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "PROJECT_NOT_FOUND"
    assert set(resp.json()["error"]) == {"code", "message", "details"}
