"""F-06 P2: document and version management (compare, edit, delete, retry, re-translate)."""

import datetime as dt
import hashlib
import uuid
from collections.abc import Iterator

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from covlens.api.routes.uploads import get_storage
from covlens.db.models.accounts import Project, User
from covlens.db.models.documents import (
    Clause,
    ClauseChunk,
    ClauseTranslation,
    Document,
    DocumentVersion,
)
from covlens.db.models.records import AuditEvent
from covlens.db.models.runs import Job, Run, RunInput
from covlens.domain.types import Role
from covlens.ingest.translate import current_prompt_version
from covlens.storage.s3 import ObjectNotFound, S3Storage

ISET = uuid.UUID("11111111-1111-1111-1111-111111111111")


@pytest.fixture(autouse=True)
def _wire(app: FastAPI, storage: S3Storage, db: Session) -> Iterator[None]:
    app.dependency_overrides[get_storage] = lambda: storage
    db.execute(text("TRUNCATE jobs, runs, audit_events CASCADE"))
    db.commit()
    yield
    app.dependency_overrides.clear()


def _assert_error(resp: httpx.Response, status: int, code: str) -> None:
    assert resp.status_code == status, resp.text
    body = resp.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message", "details"}
    assert body["error"]["code"] == code


def _doc(db: Session, project: Project, title: str = "MOCK Contract") -> Document:
    doc = Document(project_id=project.id, role="contract", folder="contracts", title=title)
    db.add(doc)
    db.commit()
    return doc


def _version(
    db: Session, doc: Document, label: str = "v1", status: str = "done", key: str | None = None
) -> DocumentVersion:
    sha = hashlib.sha256(uuid.uuid4().bytes).hexdigest()
    v = DocumentVersion(
        document_id=doc.id,
        version_label=label,
        language="en",
        is_mock=True,
        redistributable=True,
        s3_key=key or f"uploads/VL/{uuid.uuid4()}/MOCK_f06.pdf",
        sha256=sha,
        size=10,
        mime="application/pdf",
        ingest_status=status,
    )
    db.add(v)
    db.commit()
    return v


def _clause(
    db: Session, version: DocumentVersion, no: str, text_: str, language: str = "en"
) -> Clause:
    c = Clause(
        document_version_id=version.id,
        clause_no=no,
        heading=f"Heading {no}",
        text=text_,
        text_hash=hashlib.sha256(text_.encode()).hexdigest(),
        language=language,
        needs_source_check=False,
    )
    db.add(c)
    db.commit()
    return c


# --- PATCH /documents/{did} -------------------------------------------------------------------


def test_update_document_changes_title_and_folder(
    client: TestClient, auth: dict[str, str], project: Project, db: Session
) -> None:
    doc = _doc(db, project)
    resp = client.patch(
        f"/v1/documents/{doc.id}", headers=auth, json={"title": "New title", "folder": "misc"}
    )
    assert resp.status_code == 200, resp.text
    assert (resp.json()["title"], resp.json()["folder"]) == ("New title", "misc")
    only_title = client.patch(f"/v1/documents/{doc.id}", headers=auth, json={"title": "T2"})
    assert (only_title.json()["title"], only_title.json()["folder"]) == ("T2", "misc")
    events = db.scalars(select(AuditEvent.event)).all()
    assert events.count("document.updated") == 2


def test_update_document_errors(client: TestClient, auth: dict[str, str], project: Project,
                                db: Session) -> None:  # fmt: skip
    doc = _doc(db, project)
    _assert_error(client.patch(f"/v1/documents/{uuid.uuid4()}", headers=auth, json={}), 404,
                  "DOCUMENT_NOT_FOUND")  # fmt: skip
    _assert_error(client.patch(f"/v1/documents/{doc.id}", headers=auth, json={"title": None}),
                  422, "FIELD_NOT_NULLABLE")  # fmt: skip
    assert client.patch(f"/v1/documents/{doc.id}", json={"title": "x"}).status_code == 401


# --- PATCH /document-versions/{vid} -----------------------------------------------------------


def test_update_version_validity_and_note(
    client: TestClient, auth: dict[str, str], project: Project, db: Session
) -> None:
    v = _version(db, _doc(db, project))
    url = f"/v1/document-versions/{v.id}"
    resp = client.patch(
        url, headers=auth, json={"valid_from": "2025-01-01", "valid_to": "2025-12-31", "note": "n"}
    )
    assert resp.status_code == 200, resp.text
    assert (resp.json()["valid_from"], resp.json()["note"]) == ("2025-01-01", "n")
    cleared = client.patch(url, headers=auth, json={"note": None})
    assert cleared.json()["note"] is None
    assert cleared.json()["valid_to"] == "2025-12-31"  # not sent, not touched


def test_update_version_errors(client: TestClient, auth: dict[str, str], project: Project,
                               db: Session) -> None:  # fmt: skip
    v = _version(db, _doc(db, project))
    url = f"/v1/document-versions/{v.id}"
    client.patch(url, headers=auth, json={"valid_to": "2025-06-01"})
    _assert_error(client.patch(url, headers=auth, json={"valid_from": "2025-07-01"}), 422,
                  "INVALID_VALIDITY_PERIOD")  # fmt: skip
    _assert_error(client.patch(f"/v1/document-versions/{uuid.uuid4()}", headers=auth, json={}),
                  404, "VERSION_NOT_FOUND")  # fmt: skip
    assert client.patch(url, json={"note": "x"}).status_code == 401


# --- GET /documents/{did}/compare -------------------------------------------------------------


def test_compare_lists_added_removed_changed_same(
    client: TestClient, auth: dict[str, str], project: Project, db: Session
) -> None:
    doc = _doc(db, project)
    old, new = _version(db, doc, "v1"), _version(db, doc, "v2")
    _clause(db, old, "1", "Same text")
    _clause(db, new, "1", "Same text")
    _clause(db, old, "2", "Old wording")
    _clause(db, new, "2", "New wording")
    _clause(db, old, "3", "Gone clause")
    _clause(db, new, "4", "x" * 500)
    resp = client.get(
        f"/v1/documents/{doc.id}/compare", headers=auth, params={"from": old.id, "to": new.id}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["counts"] == {"added": 1, "removed": 1, "changed": 1, "same": 1}
    assert [c["clause_no"] for c in body["added"]] == ["4"]
    assert [c["clause_no"] for c in body["removed"]] == ["3"]
    assert body["changed"][0]["excerpt"] == "New wording"
    assert body["changed"][0]["from_excerpt"] == "Old wording"
    assert [c["clause_no"] for c in body["same"]] == ["1"]
    assert len(body["added"][0]["excerpt"]) < 200  # an excerpt, never the full text


def test_compare_rejects_foreign_version_and_missing_document(
    client: TestClient, auth: dict[str, str], project: Project, db: Session
) -> None:
    doc, other = _doc(db, project), _doc(db, project, "Other")
    mine, theirs = _version(db, doc), _version(db, other)
    resp = client.get(
        f"/v1/documents/{doc.id}/compare", headers=auth, params={"from": mine.id, "to": theirs.id}
    )
    _assert_error(resp, 422, "VERSION_NOT_IN_DOCUMENT")
    assert resp.json()["error"]["details"]["version_ids"] == [str(theirs.id)]
    _assert_error(
        client.get(
            f"/v1/documents/{uuid.uuid4()}/compare",
            headers=auth,
            params={"from": mine.id, "to": mine.id},
        ),
        404,
        "DOCUMENT_NOT_FOUND",
    )
    assert client.get(f"/v1/documents/{doc.id}/compare").status_code == 401


# --- DELETE /document-versions/{vid} ----------------------------------------------------------


def test_delete_version_removes_rows_object_and_records_audit(
    client: TestClient, auth: dict[str, str], project: Project, db: Session, storage: S3Storage
) -> None:
    doc = _doc(db, project)
    keep, gone = _version(db, doc, "v1"), _version(db, doc, "v2")
    key = f"uploads/VL/{uuid.uuid4()}/MOCK_gone.pdf"
    gone.s3_key = key
    db.commit()
    storage.put_bytes(key, b"MOCK", "application/pdf")
    clause = _clause(db, gone, "1", "text")
    db.add(
        ClauseChunk(
            clause_id=clause.id, seq=0, text="text", embedding=[0.0] * 1024,
            tsv=func.to_tsvector("simple", "text"),
        )
    )  # fmt: skip
    db.add(Job(kind="document.ingest", payload={"document_version_id": str(gone.id)}))
    db.commit()

    gone_id, keep_id, doc_id = gone.id, keep.id, doc.id
    resp = client.delete(f"/v1/document-versions/{gone_id}", headers=auth)
    assert resp.status_code == 204, resp.text
    db.expire_all()
    assert db.get(DocumentVersion, gone_id) is None
    assert db.get(DocumentVersion, keep_id) is not None
    assert db.get(Document, doc_id) is not None
    assert db.scalar(select(func.count()).select_from(Clause)) == 0
    assert db.scalar(select(func.count()).select_from(ClauseChunk)) == 0
    assert db.scalar(select(func.count()).select_from(Job)) == 0
    with pytest.raises(ObjectNotFound):
        storage.head(key)
    event = db.scalar(select(AuditEvent).where(AuditEvent.event == "document_version.deleted"))
    assert event is not None and event.target == str(gone_id)

    # The last version takes the empty document with it.
    assert client.delete(f"/v1/document-versions/{keep_id}", headers=auth).status_code == 204
    db.expire_all()
    assert db.get(Document, doc_id) is None


def test_delete_version_pinned_by_a_run_is_409(
    client: TestClient, auth: dict[str, str], project: Project, db: Session,
    users: dict[Role, User],
) -> None:  # fmt: skip
    v = _version(db, _doc(db, project))
    run = Run(
        project_id=project.id, run_no="VL-R0001", period_start=dt.date(2025, 4, 1),
        period_end=dt.date(2026, 3, 31), tz="UTC", reference_date=dt.date(2025, 12, 31),
        status="waiting_review", current_input_set_id=ISET, missing=[],
        requested_by=users[Role.OPERATOR].id,
    )  # fmt: skip
    db.add(run)
    db.commit()
    db.add(
        RunInput(run_id=run.id, input_set_id=ISET, role="contract",
                 document_version_id=v.id, sha256="s", s3_key="k")
    )  # fmt: skip
    db.commit()
    _assert_error(client.delete(f"/v1/document-versions/{v.id}", headers=auth), 409,
                  "VERSION_PINNED")  # fmt: skip
    db.expire_all()
    assert db.get(DocumentVersion, v.id) is not None


def test_delete_version_other_errors(client: TestClient, auth: dict[str, str], project: Project,
                                     db: Session) -> None:  # fmt: skip
    running = _version(db, _doc(db, project), status="running")
    _assert_error(client.delete(f"/v1/document-versions/{running.id}", headers=auth), 409,
                  "VERSION_INGESTING")  # fmt: skip
    _assert_error(client.delete(f"/v1/document-versions/{uuid.uuid4()}", headers=auth), 404,
                  "VERSION_NOT_FOUND")  # fmt: skip
    assert client.delete(f"/v1/document-versions/{running.id}").status_code == 401


# --- POST /document-versions/{vid}/ingest:retry -----------------------------------------------


def test_ingest_retry_requeues_a_failed_version(
    client: TestClient, auth: dict[str, str], project: Project, db: Session
) -> None:
    v = _version(db, _doc(db, project), status="failed")
    resp = client.post(f"/v1/document-versions/{v.id}/ingest:retry", headers=auth)
    assert resp.status_code == 202, resp.text
    assert resp.json()["ingest_status"] == "queued"
    job = db.scalar(select(Job))
    assert job is not None
    assert (job.kind, job.status, job.payload) == (
        "document.ingest",
        "queued",
        {"document_version_id": str(v.id)},
    )
    # Now queued, so a second click is a state conflict.
    _assert_error(client.post(f"/v1/document-versions/{v.id}/ingest:retry", headers=auth), 409,
                  "INGEST_NOT_FAILED")  # fmt: skip
    assert db.scalar(select(func.count()).select_from(Job)) == 1


def test_ingest_retry_errors(client: TestClient, auth: dict[str, str], project: Project,
                             db: Session) -> None:  # fmt: skip
    done = _version(db, _doc(db, project), status="done")
    _assert_error(client.post(f"/v1/document-versions/{done.id}/ingest:retry", headers=auth),
                  409, "INGEST_NOT_FAILED")  # fmt: skip
    _assert_error(client.post(f"/v1/document-versions/{uuid.uuid4()}/ingest:retry",
                              headers=auth), 404, "VERSION_NOT_FOUND")  # fmt: skip
    assert client.post(f"/v1/document-versions/{done.id}/ingest:retry").status_code == 401


# --- POST /clauses/{cid}/translation ----------------------------------------------------------


def _translation(db: Session, clause: Clause, status: str) -> None:
    db.add(
        ClauseTranslation(
            text_hash=clause.text_hash,
            target_lang="ko",
            text="번역" if status == "done" else None,
            status=status,
            prompt_version=current_prompt_version(),
        )
    )
    db.commit()


@pytest.mark.parametrize("status", ["failed", "check_failed"])
def test_translation_retry_enqueues_a_job(
    client: TestClient, auth: dict[str, str], reviewer_auth: dict[str, str], project: Project,
    db: Session, status: str,
) -> None:  # fmt: skip
    clause = _clause(db, _version(db, _doc(db, project)), "1", f"Text {status}")
    _translation(db, clause, status)
    resp = client.post(f"/v1/clauses/{clause.id}/translation", headers=reviewer_auth)
    assert resp.status_code == 202, resp.text
    job = db.scalar(select(Job).where(Job.id == uuid.UUID(resp.json()["job_id"])))
    assert job is not None
    assert (job.kind, job.payload) == ("clause.translate", {"clause_id": str(clause.id)})
    # The same clause cannot be queued twice.
    _assert_error(client.post(f"/v1/clauses/{clause.id}/translation", headers=auth), 409,
                  "TRANSLATION_ALREADY_QUEUED")  # fmt: skip


def test_translation_retry_errors(client: TestClient, auth: dict[str, str], project: Project,
                                  db: Session) -> None:  # fmt: skip
    version = _version(db, _doc(db, project))
    done = _clause(db, version, "1", "Done text")
    _translation(db, done, "done")
    untouched = _clause(db, version, "2", "No translation row")
    korean = _clause(db, version, "3", "한국어 조항", language="ko")
    for clause in (done, untouched, korean):
        _assert_error(client.post(f"/v1/clauses/{clause.id}/translation", headers=auth), 409,
                      "TRANSLATION_NOT_RETRYABLE")  # fmt: skip
    _assert_error(client.post(f"/v1/clauses/{uuid.uuid4()}/translation", headers=auth), 404,
                  "CLAUSE_NOT_FOUND")  # fmt: skip
    assert client.post(f"/v1/clauses/{done.id}/translation").status_code == 401
    assert db.scalar(select(func.count()).select_from(Job)) == 0
