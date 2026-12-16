"""F-03 (write half): run preview and intake. Documents are built straight in the DB (no S3)."""

import datetime as dt
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from covlens.db.models.accounts import Project, User
from covlens.db.models.documents import Document, DocumentVersion
from covlens.db.models.runs import Job, Run
from covlens.domain.types import Role

PERIOD = {"start": "2025-04-01", "end": "2026-03-31", "tz": "Europe/London"}
BODY_REF = "2025-12-31"


@pytest.fixture(autouse=True)
def _clean(db: Session) -> None:
    db.execute(text("TRUNCATE jobs, runs CASCADE"))
    db.commit()


def _body(project: Project, **extra: Any) -> dict[str, Any]:
    return {
        "project_id": str(project.id),
        "period": PERIOD,
        "reference_date": BODY_REF,
        **extra,
    }


def _version(
    db: Session,
    project: Project,
    role: str,
    title: str,
    label: str,
    valid_from: dt.date | None = None,
    valid_to: dt.date | None = None,
    document: Document | None = None,
) -> DocumentVersion:
    if document is None:
        document = Document(project_id=project.id, role=role, title=title)
        db.add(document)
        db.flush()
    row = DocumentVersion(
        document_id=document.id,
        version_label=label,
        valid_from=valid_from,
        valid_to=valid_to,
        language="en",
        is_mock=True,
        redistributable=False,
        s3_key=f"MOCK_{uuid.uuid4()}",
        sha256=uuid.uuid4().hex + uuid.uuid4().hex,
        size=1,
        mime="application/pdf",
    )
    db.add(row)
    db.commit()
    return row


def _counts(db: Session) -> tuple[int, int]:
    return (
        db.scalar(select(func.count()).select_from(Run)) or 0,
        db.scalar(select(func.count()).select_from(Job)) or 0,
    )


def test_preview_selects_excludes_and_reports_missing_and_conflicts(
    client: TestClient, auth: dict[str, str], project: Project, db: Session
) -> None:
    d = dt.date
    # license: v1 replaced by v2 (superseded); model: a version valid only in the future.
    old = _version(db, project, "license", "MOCK license", "v1", d(2024, 1, 1), d(2025, 6, 30))
    _version(
        db, project, "license", "MOCK license", "v2", d(2025, 7, 1), None, document=_doc(db, old)
    )
    _version(db, project, "model", "MOCK model", "m1", d(2030, 1, 1), None)
    # actuals: two documents' worth of overlap in one document -> conflict.
    a1 = _version(db, project, "actuals", "MOCK actuals", "a1", d(2025, 1, 1), d(2026, 1, 1))
    a2 = _version(
        db,
        project,
        "actuals",
        "MOCK actuals",
        "a2",
        d(2025, 6, 1),
        d(2026, 6, 1),
        document=_doc(db, a1),
    )
    before = _counts(db)

    resp = client.post("/v1/runs:preview", json=_body(project), headers=auth)

    assert resp.status_code == 200
    out = resp.json()
    assert [(i["role"], i["version_label"]) for i in out["inputs"]] == [("license", "v2")]
    assert out["inputs"][0]["title"] == "MOCK license"
    assert out["inputs"][0]["is_mock"] is True
    assert len(out["inputs"][0]["sha256"]) == 64
    reasons = {(e["version_label"], e["reason"]) for e in out["exclusions"]}
    assert ("v1", "superseded") in reasons
    assert ("m1", "not_valid_on_reference_date") in reasons
    assert out["missing"] == ["model"]
    (conflict,) = out["version_conflicts"]
    assert conflict["role"] == "actuals"
    assert set(conflict["candidate_version_ids"]) == {str(a1.id), str(a2.id)}
    assert out["warnings"] == []
    assert _counts(db) == before


def _doc(db: Session, version: DocumentVersion) -> Document:
    return db.get(Document, version.document_id)  # type: ignore[return-value]


@pytest.mark.parametrize("path", ["/v1/runs:preview", "/v1/runs"])
def test_unknown_project_is_404(client: TestClient, auth: dict[str, str], path: str) -> None:
    body = {"project_id": str(uuid.uuid4()), "period": PERIOD, "reference_date": BODY_REF}
    resp = client.post(path, json=body, headers=auth)
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "PROJECT_NOT_FOUND"


@pytest.mark.parametrize("path", ["/v1/runs:preview", "/v1/runs"])
def test_reversed_period_and_bad_tz_are_422(
    client: TestClient, auth: dict[str, str], project: Project, path: str
) -> None:
    reversed_body = _body(project)
    reversed_body["period"] = {"start": "2026-03-31", "end": "2025-04-01", "tz": "UTC"}
    resp = client.post(path, json=reversed_body, headers=auth)
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "INVALID_PERIOD"

    bad_tz = _body(project)
    bad_tz["period"] = {**PERIOD, "tz": "Mars/Olympus"}
    resp = client.post(path, json=bad_tz, headers=auth)
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "INVALID_TIMEZONE"


@pytest.mark.parametrize("path", ["/v1/runs:preview", "/v1/runs"])
def test_roles_and_authentication(
    client: TestClient,
    auth: dict[str, str],
    reviewer_auth: dict[str, str],
    project: Project,
    db: Session,
    path: str,
) -> None:
    # Only operator and reviewer exist (04 §2.1) and a reviewer holds operator rights (05 §1),
    # so there is no 403 case to build: the guard is "authenticated and one of the two".
    anonymous = client.post(path, json=_body(project))
    assert anonymous.status_code == 401
    assert _counts(db) == (0, 0)

    assert client.post(path, json=_body(project), headers=auth).status_code in (200, 201)
    assert client.post(path, json=_body(project), headers=reviewer_auth).status_code in (200, 201)


def test_intake_creates_queued_run_and_start_job(
    client: TestClient,
    auth: dict[str, str],
    project: Project,
    users: dict[Role, User],
    db: Session,
) -> None:
    resp = client.post("/v1/runs", json=_body(project, reason="quarter_close"), headers=auth)

    assert resp.status_code == 201
    out = resp.json()
    assert out["existing"] is False
    assert out["run"]["status"] == "queued"
    assert out["run"]["run_no"] == "VL-R1"
    assert out["run"]["reason"] == "quarter_close"
    run = db.get(Run, uuid.UUID(out["run"]["id"]))
    assert run is not None
    assert run.requested_by == users[Role.OPERATOR].id
    assert run.reason == "quarter_close"
    assert run.tz == "Europe/London"
    assert run.parent_run_id is None
    (job,) = db.scalars(select(Job)).all()
    assert job.kind == "run.start"
    assert job.run_id == run.id
    assert job.payload == {"run_id": str(run.id)}


def test_same_period_again_returns_existing_without_new_job(
    client: TestClient, auth: dict[str, str], project: Project, db: Session
) -> None:
    first = client.post("/v1/runs", json=_body(project), headers=auth).json()
    resp = client.post("/v1/runs", json=_body(project), headers=auth)

    assert resp.status_code == 200
    out = resp.json()
    assert out["existing"] is True
    assert out["run"]["id"] == first["run"]["id"]
    assert _counts(db) == (1, 1)


def test_rerun_after_published_links_parent_and_numbers_r2(
    client: TestClient, auth: dict[str, str], project: Project, db: Session
) -> None:
    first = client.post("/v1/runs", json=_body(project), headers=auth).json()["run"]
    db.execute(text("UPDATE runs SET status = 'published'"))
    db.commit()

    resp = client.post("/v1/runs", json=_body(project), headers=auth)

    assert resp.status_code == 201
    run = resp.json()["run"]
    assert run["run_no"] == "VL-R2"
    assert run["parent_run_id"] == first["id"]
    assert run["previous_run_no"] == "VL-R1"
    assert run["revision"] == 2


def test_other_period_is_a_separate_run(
    client: TestClient, auth: dict[str, str], project: Project, db: Session
) -> None:
    first = client.post("/v1/runs", json=_body(project), headers=auth).json()["run"]
    other = _body(project)
    other["period"] = {"start": "2026-04-01", "end": "2027-03-31", "tz": "UTC"}

    resp = client.post("/v1/runs", json=other, headers=auth)

    assert resp.status_code == 201
    assert resp.json()["run"]["id"] != first["id"]
    assert resp.json()["run"]["run_no"] == "VL-R2"
    assert resp.json()["run"]["parent_run_id"] is None
    assert _counts(db) == (2, 2)


def test_reason_is_null_when_not_given(
    client: TestClient, auth: dict[str, str], project: Project, db: Session
) -> None:
    resp = client.post("/v1/runs", json=_body(project), headers=auth)

    assert resp.status_code == 201
    assert resp.json()["run"]["reason"] is None
    assert db.scalar(select(Run.reason)) is None


def test_intake_is_allowed_with_no_documents(
    client: TestClient, auth: dict[str, str], project: Project
) -> None:
    resp = client.post("/v1/runs", json=_body(project), headers=auth)
    assert resp.status_code == 201
