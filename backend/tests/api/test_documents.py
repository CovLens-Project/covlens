"""F-02: upload URL -> registration -> document.ingest job; documents and page images."""

import base64
import hashlib
import json
import uuid
from collections.abc import Iterator

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from covlens.api.routes import documents as documents_module
from covlens.api.routes.uploads import get_storage
from covlens.db.models.accounts import Project, User
from covlens.db.models.documents import Document, DocumentVersion, Upload
from covlens.db.models.runs import Job
from covlens.domain.types import Role
from covlens.storage.s3 import S3Storage

PDF_MIME = "application/pdf"
CONTENT = b"%PDF-1.4 MOCK_contract content"


@pytest.fixture(autouse=True)
def _wire(app: FastAPI, storage: S3Storage, db: Session) -> Iterator[None]:
    app.dependency_overrides[get_storage] = lambda: storage
    db.execute(text("TRUNCATE jobs"))
    db.commit()
    yield
    app.dependency_overrides.clear()


def _issue(
    client: TestClient,
    auth: dict[str, str],
    project: Project,
    filename: str = "MOCK_contract.pdf",
    size: int | None = None,
    mime: str = PDF_MIME,
) -> httpx.Response:
    return client.post(
        "/v1/uploads",
        headers=auth,
        json={
            "project_id": str(project.id),
            "filename": filename,
            "size": len(CONTENT) if size is None else size,
            "mime": mime,
        },
    )


def _put(issued: dict[str, object], data: bytes = CONTENT) -> None:
    resp = httpx.put(str(issued["url"]), content=data, headers=issued["headers"])  # type: ignore[arg-type]
    resp.raise_for_status()


def _register_body(upload_id: str, **overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "upload_id": upload_id,
        "role": "contract",
        "folder": "contracts",
        "title": "MOCK Contract",
        "version_label": "v1",
        "valid_from": "2025-01-01",
        "valid_to": "2025-12-31",
        "language": "en",
        "is_mock": True,
        "redistributable": True,
        "note": "mock fixture",
    }
    body.update(overrides)
    return body


def _upload_and_register(
    client: TestClient,
    auth: dict[str, str],
    project: Project,
    data: bytes = CONTENT,
    filename: str = "MOCK_contract.pdf",
    **overrides: object,
) -> httpx.Response:
    issued = _issue(client, auth, project, filename=filename, size=len(data)).json()
    _put(issued, data)
    return client.post(
        f"/v1/projects/{project.id}/documents",
        headers=auth,
        json=_register_body(issued["upload_id"], **overrides),
    )


def _assert_error(resp: httpx.Response, status: int, code: str) -> None:
    assert resp.status_code == status, resp.text
    body = resp.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message", "details"}
    assert body["error"]["code"] == code


# --- upload -> register -> job ----------------------------------------------------------------


def test_upload_register_creates_version_and_ingest_job(
    client: TestClient, auth: dict[str, str], project: Project, db: Session, storage: S3Storage
) -> None:
    issued_resp = _issue(client, auth, project)
    assert issued_resp.status_code == 201
    issued = issued_resp.json()
    assert issued["headers"] == {"Content-Type": PDF_MIME}
    assert "X-Amz-Signature" in issued["url"]
    row = db.scalar(select(Upload).where(Upload.id == uuid.UUID(issued["upload_id"])))
    assert row is not None
    assert row.s3_key == f"uploads/VL/{issued['upload_id']}/MOCK_contract.pdf"
    assert not row.used

    _put(issued)
    resp = client.post(
        f"/v1/projects/{project.id}/documents",
        headers=auth,
        json=_register_body(issued["upload_id"]),
    )
    assert resp.status_code == 201, resp.text
    version = resp.json()
    assert version["ingest_status"] == "queued"
    assert version["sha256"] == hashlib.sha256(CONTENT).hexdigest()
    assert version["size"] == len(CONTENT)
    assert version["is_mock"] is True
    assert version["redistributable"] is True
    assert version["mime"] == PDF_MIME

    db.expire_all()
    assert db.get(Upload, row.id).used is True  # type: ignore[union-attr]
    jobs = db.scalars(select(Job)).all()
    assert len(jobs) == 1
    assert jobs[0].kind == "document.ingest"
    assert jobs[0].status == "queued"
    assert jobs[0].run_id is None
    assert jobs[0].payload == {"document_version_id": version["id"]}
    doc = db.get(Document, uuid.UUID(version["document_id"]))
    assert doc is not None
    assert (doc.role, doc.folder, doc.title) == ("contract", "contracts", "MOCK Contract")
    stored = db.get(DocumentVersion, uuid.UUID(version["id"]))
    assert stored is not None
    assert stored.uploaded_by == db.scalar(select(User.id).where(User.role == "operator"))


def test_register_new_version_of_existing_document(
    client: TestClient, auth: dict[str, str], project: Project, db: Session
) -> None:
    first = _upload_and_register(client, auth, project).json()
    second = _upload_and_register(
        client,
        auth,
        project,
        data=CONTENT + b" v2",
        document_id=first["document_id"],
        version_label="v2",
    )
    assert second.status_code == 201, second.text
    assert second.json()["document_id"] == first["document_id"]
    assert (
        db.scalar(select(Document.id).where(Document.id != uuid.UUID(first["document_id"]))) is None
    )
    detail = client.get(f"/v1/documents/{first['document_id']}", headers=auth).json()
    assert [v["version_label"] for v in detail["versions"]] == ["v2", "v1"]
    assert detail["latest_version"]["version_label"] == "v2"
    assert len(db.scalars(select(Job)).all()) == 2


def test_new_version_with_other_role_is_rejected(
    client: TestClient, auth: dict[str, str], project: Project
) -> None:
    first = _upload_and_register(client, auth, project).json()
    resp = _upload_and_register(
        client, auth, project, data=b"other", document_id=first["document_id"], role="license"
    )
    _assert_error(resp, 422, "DOCUMENT_ROLE_MISMATCH")


def test_same_content_for_same_document_is_conflict(
    client: TestClient, auth: dict[str, str], project: Project, db: Session
) -> None:
    first = _upload_and_register(client, auth, project).json()
    resp = _upload_and_register(client, auth, project, document_id=first["document_id"])
    _assert_error(resp, 409, "DUPLICATE_VERSION")
    assert len(db.scalars(select(Job)).all()) == 1


def test_registering_same_upload_twice_is_conflict(
    client: TestClient, auth: dict[str, str], project: Project, db: Session
) -> None:
    issued = _issue(client, auth, project).json()
    _put(issued)
    url = f"/v1/projects/{project.id}/documents"
    body = _register_body(issued["upload_id"])
    assert client.post(url, headers=auth, json=body).status_code == 201
    again = client.post(url, headers=auth, json=body)
    _assert_error(again, 409, "UPLOAD_ALREADY_USED")
    assert len(db.scalars(select(Job)).all()) == 1
    assert len(db.scalars(select(DocumentVersion)).all()) == 1


def test_register_without_uploaded_object_is_conflict(
    client: TestClient, auth: dict[str, str], project: Project, db: Session
) -> None:
    issued = _issue(client, auth, project).json()  # signed, but nothing PUT
    resp = client.post(
        f"/v1/projects/{project.id}/documents",
        headers=auth,
        json=_register_body(issued["upload_id"]),
    )
    _assert_error(resp, 409, "UPLOAD_OBJECT_MISSING")
    db.expire_all()
    assert db.get(Upload, uuid.UUID(issued["upload_id"])).used is False  # type: ignore[union-attr]
    assert db.scalars(select(Job)).all() == []
    assert db.scalars(select(Document)).all() == []


def test_register_unknown_or_foreign_upload_is_404(
    client: TestClient, auth: dict[str, str], project: Project, db: Session
) -> None:
    other = Project(code="AT", name="Atlantic", language="es", config_key="at")
    db.add(other)
    db.commit()
    issued = _issue(client, auth, other).json()
    _put(issued)
    foreign = client.post(
        f"/v1/projects/{project.id}/documents",
        headers=auth,
        json=_register_body(issued["upload_id"]),
    )
    _assert_error(foreign, 404, "UPLOAD_NOT_FOUND")
    unknown = client.post(
        f"/v1/projects/{project.id}/documents",
        headers=auth,
        json=_register_body(str(uuid.uuid4())),
    )
    _assert_error(unknown, 404, "UPLOAD_NOT_FOUND")


def test_register_rejects_inverted_validity(
    client: TestClient, auth: dict[str, str], project: Project
) -> None:
    resp = _upload_and_register(
        client, auth, project, valid_from="2026-01-01", valid_to="2025-01-01"
    )
    _assert_error(resp, 422, "INVALID_VALIDITY_PERIOD")


# --- size and type ----------------------------------------------------------------------------


def test_declared_size_over_limit_is_413(
    client: TestClient, auth: dict[str, str], project: Project, db: Session
) -> None:
    resp = _issue(client, auth, project, size=100 * 1024 * 1024 + 1)
    _assert_error(resp, 413, "FILE_TOO_LARGE")
    assert db.scalars(select(Upload)).all() == []
    assert _issue(client, auth, project, size=100 * 1024 * 1024).status_code == 201


def test_uploaded_object_over_limit_is_413_and_deleted(
    client: TestClient,
    auth: dict[str, str],
    project: Project,
    storage: S3Storage,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # I-17: a signed PUT cannot cap the size, so registration checks HEAD and deletes.
    monkeypatch.setattr(documents_module, "MAX_UPLOAD_BYTES", 10)
    issued = _issue(client, auth, project).json()
    _put(issued)
    resp = client.post(
        f"/v1/projects/{project.id}/documents",
        headers=auth,
        json=_register_body(issued["upload_id"]),
    )
    _assert_error(resp, 413, "FILE_TOO_LARGE")
    key = db.get(Upload, uuid.UUID(issued["upload_id"])).s3_key  # type: ignore[union-attr]
    with pytest.raises(Exception, match="not found"):
        storage.head(key)
    assert db.scalars(select(Job)).all() == []


@pytest.mark.parametrize(
    ("filename", "mime"),
    [
        ("MOCK_tool.exe", "application/octet-stream"),
        ("MOCK_contract.pdf", "text/csv"),
        ("MOCK_contract.pdf", "application/octet-stream"),
        ("MOCK_noext", PDF_MIME),
        ("MOCK_data.csv", PDF_MIME),
    ],
)
def test_unsupported_type_is_422(
    client: TestClient,
    auth: dict[str, str],
    project: Project,
    filename: str,
    mime: str,
    db: Session,
) -> None:
    _assert_error(
        _issue(client, auth, project, filename=filename, mime=mime), 422, "UNSUPPORTED_FILE_TYPE"
    )
    assert db.scalars(select(Upload)).all() == []


@pytest.mark.parametrize(
    ("filename", "mime"),
    [
        ("a.PDF", PDF_MIME),
        ("a.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        ("a.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ("a.xlsm", "application/vnd.ms-excel.sheet.macroEnabled.12"),
        ("a.csv", "text/csv; charset=utf-8"),
        ("a.json", "application/json"),
        ("a.zip", "application/zip"),
    ],
)
def test_allowed_types(
    client: TestClient, auth: dict[str, str], project: Project, filename: str, mime: str
) -> None:
    assert _issue(client, auth, project, filename=filename, mime=mime).status_code == 201


def test_unusable_filename_and_bad_size_are_422(
    client: TestClient, auth: dict[str, str], project: Project
) -> None:
    _assert_error(_issue(client, auth, project, filename=".."), 422, "INVALID_FILENAME")
    _assert_error(_issue(client, auth, project, size=0), 422, "VALIDATION_ERROR")


def test_path_in_filename_stays_inside_upload_prefix(
    client: TestClient, auth: dict[str, str], project: Project, db: Session
) -> None:
    issued = _issue(client, auth, project, filename="../../etc/MOCK_x.pdf").json()
    key = db.get(Upload, uuid.UUID(issued["upload_id"])).s3_key  # type: ignore[union-attr]
    assert key == f"uploads/VL/{issued['upload_id']}/MOCK_x.pdf"


def test_upload_for_unknown_project_is_404(client: TestClient, auth: dict[str, str]) -> None:
    resp = client.post(
        "/v1/uploads",
        headers=auth,
        json={"project_id": str(uuid.uuid4()), "filename": "a.pdf", "size": 5, "mime": PDF_MIME},
    )
    _assert_error(resp, 404, "PROJECT_NOT_FOUND")


# --- roles ------------------------------------------------------------------------------------


def test_unauthenticated_requests_are_401(client: TestClient, project: Project) -> None:
    for method, path in [
        ("POST", "/v1/uploads"),
        ("POST", f"/v1/projects/{project.id}/documents"),
        ("GET", f"/v1/projects/{project.id}/documents"),
        ("GET", f"/v1/documents/{uuid.uuid4()}"),
        ("GET", "/v1/projects"),
    ]:
        resp = client.request(method, path, json={} if method == "POST" else None)
        _assert_error(resp, 401, "AUTH_REQUIRED")


def test_alg_none_token_is_rejected(client: TestClient, users: dict[Role, User]) -> None:
    # I-24: a token without a signature must not authenticate, even with a real user id.
    def b64(obj: dict[str, object]) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()

    token = (
        f"{b64({'alg': 'none', 'typ': 'JWT'})}."
        f"{b64({'sub': str(users[Role.OPERATOR].id), 'role': 'operator', 'exp': 4102444800})}."
    )
    resp = client.get("/v1/projects", headers={"Authorization": f"Bearer {token}"})
    _assert_error(resp, 401, "INVALID_TOKEN")


def test_reviewer_holds_operator_permissions(
    client: TestClient, reviewer_auth: dict[str, str], project: Project
) -> None:
    # 05 §1: a reviewer can do everything an operator can. There is no read-only role.
    resp = _upload_and_register(client, reviewer_auth, project)
    assert resp.status_code == 201, resp.text
    assert client.get(f"/v1/projects/{project.id}", headers=reviewer_auth).status_code == 200


# --- reads ------------------------------------------------------------------------------------


def test_list_documents_filters_and_latest_version(
    client: TestClient, auth: dict[str, str], project: Project
) -> None:
    a = _upload_and_register(
        client, auth, project, data=b"a", title="Alpha_100%", folder="f1"
    ).json()
    _upload_and_register(client, auth, project, data=b"b", title="Beta", folder="f2")
    _upload_and_register(
        client, auth, project, data=b"c", document_id=a["document_id"], version_label="v2"
    )
    base = f"/v1/projects/{project.id}/documents"

    everything = client.get(base, headers=auth).json()
    assert everything["total"] == 2
    assert [d["title"] for d in everything["items"]] == ["Alpha_100%", "Beta"]
    alpha = everything["items"][0]
    assert alpha["latest_version"]["version_label"] == "v2"
    assert alpha["is_mock"] is True

    assert [
        d["title"] for d in client.get(base, params={"folder": "f2"}, headers=auth).json()["items"]
    ] == ["Beta"]
    assert client.get(base, params={"q": "alp"}, headers=auth).json()["total"] == 1
    # LIKE wildcards in q are literal.
    assert client.get(base, params={"q": "%"}, headers=auth).json()["total"] == 1
    assert client.get(base, params={"q": "a_b"}, headers=auth).json()["total"] == 0
    page = client.get(base, params={"limit": 1, "offset": 1}, headers=auth).json()
    assert page["total"] == 2 and len(page["items"]) == 1


def test_list_documents_unknown_project_is_404(client: TestClient, auth: dict[str, str]) -> None:
    resp = client.get(f"/v1/projects/{uuid.uuid4()}/documents", headers=auth)
    _assert_error(resp, 404, "PROJECT_NOT_FOUND")


def test_get_document_unknown_is_404(client: TestClient, auth: dict[str, str]) -> None:
    _assert_error(
        client.get(f"/v1/documents/{uuid.uuid4()}", headers=auth), 404, "DOCUMENT_NOT_FOUND"
    )


def test_document_detail_shows_ingest_failure(
    client: TestClient, auth: dict[str, str], project: Project, db: Session
) -> None:
    version = _upload_and_register(client, auth, project).json()
    job = db.scalar(select(Job))
    assert job is not None
    job.status, job.attempts, job.last_error = "failed", 3, "ParseError: bad xref"
    stored = db.get(DocumentVersion, uuid.UUID(version["id"]))
    assert stored is not None
    stored.ingest_status = "failed"
    db.commit()
    detail = client.get(f"/v1/documents/{version['document_id']}", headers=auth).json()
    assert detail["versions"][0]["ingest_status"] == "failed"
    assert detail["ingest_failures"] == [
        {"version_id": version["id"], "message": "ParseError: bad xref", "attempts": 3}
    ]


# --- originals are never handed out -----------------------------------------------------------


def test_no_original_download_url_in_any_response(
    client: TestClient, auth: dict[str, str], project: Project
) -> None:
    version = _upload_and_register(client, auth, project).json()
    texts = [
        json.dumps(version),
        client.get(f"/v1/projects/{project.id}/documents", headers=auth).text,
        client.get(f"/v1/documents/{version['document_id']}", headers=auth).text,
        client.get(f"/v1/projects/{project.id}", headers=auth).text,
    ]
    for body in texts:
        assert "uploads/" not in body
        assert "s3_key" not in body
        assert "X-Amz" not in body
        assert "http" not in body.replace("https://", "")  # no URLs at all in metadata


def test_no_download_route_in_openapi(client: TestClient) -> None:
    spec = client.get("/openapi.json").json()
    for path in spec["paths"]:
        assert "download" not in path
        assert "/file" not in path


# --- page images ------------------------------------------------------------------------------


def _version_with_page(
    client: TestClient,
    auth: dict[str, str],
    project: Project,
    storage: S3Storage,
    *,
    redistributable: bool,
    with_page: bool = True,
) -> dict[str, object]:
    # Unique content: page keys derive from the hash and objects outlive a test.
    version: dict[str, object] = _upload_and_register(
        client, auth, project, data=CONTENT + uuid.uuid4().bytes, redistributable=redistributable
    ).json()
    if with_page:
        storage.put_bytes(f"pages/{version['sha256']}/1.png", b"\x89PNG MOCK", "image/png")
    return version


def test_page_image_for_redistributable_version(
    client: TestClient, auth: dict[str, str], project: Project, storage: S3Storage
) -> None:
    version = _version_with_page(client, auth, project, storage, redistributable=True)
    resp = client.get(f"/v1/document-versions/{version['id']}/pages/1", headers=auth)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["page"] == 1
    assert body["bboxes"] == []
    assert f"pages/{version['sha256']}/1.png" in body["page_image_url"]
    assert "X-Amz-Signature" in body["page_image_url"]
    assert "uploads/" not in body["page_image_url"]
    assert httpx.get(body["page_image_url"]).content == b"\x89PNG MOCK"


def test_page_image_refused_for_non_redistributable_version(
    client: TestClient, auth: dict[str, str], project: Project, storage: S3Storage
) -> None:
    version = _version_with_page(client, auth, project, storage, redistributable=False)
    resp = client.get(f"/v1/document-versions/{version['id']}/pages/1", headers=auth)
    _assert_error(resp, 403, "PAGE_IMAGE_NOT_REDISTRIBUTABLE")
    assert "http" not in resp.text.replace("https://", "")


def test_page_image_missing_object_unknown_version_and_bad_page(
    client: TestClient, auth: dict[str, str], project: Project, storage: S3Storage
) -> None:
    version = _version_with_page(
        client, auth, project, storage, redistributable=True, with_page=False
    )
    _assert_error(
        client.get(f"/v1/document-versions/{version['id']}/pages/1", headers=auth),
        404,
        "PAGE_IMAGE_NOT_READY",
    )
    _assert_error(
        client.get(f"/v1/document-versions/{uuid.uuid4()}/pages/1", headers=auth),
        404,
        "VERSION_NOT_FOUND",
    )
    _assert_error(
        client.get(f"/v1/document-versions/{version['id']}/pages/0", headers=auth),
        422,
        "VALIDATION_ERROR",
    )
