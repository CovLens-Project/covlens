"""F-01: the P1 contract exists, stubs answer 501 in the shared error shape (05 §2)."""

import uuid

import pytest
from fastapi.testclient import TestClient
from httpx import Response

RID = "11111111-1111-1111-1111-111111111111"

# 05 §2, priority P1, written out by hand on purpose. Paths are relative to /v1.
P1_ENDPOINTS = [
    ("POST", "/auth/login"),
    ("GET", "/me"),
    ("GET", "/health"),
    ("GET", "/projects"),
    ("GET", "/projects/{pid}"),
    ("GET", "/projects/{pid}/documents"),
    ("POST", "/uploads"),
    ("POST", "/projects/{pid}/documents"),
    ("GET", "/documents/{did}"),
    ("GET", "/document-versions/{vid}/clauses"),
    ("GET", "/document-versions/{vid}/pages/{n}"),
    ("GET", "/projects/{pid}/rules"),
    ("GET", "/rule-versions/{rvid}"),
    ("GET", "/projects/{pid}/mappings"),
    ("GET", "/runs"),
    ("POST", "/runs:preview"),
    ("POST", "/runs"),
    ("GET", "/runs/{rid}"),
    ("GET", "/runs/{rid}/findings"),
    ("GET", "/findings/{fid}"),
    ("GET", "/runs/{rid}/checklist"),
    ("PUT", "/runs/{rid}/checklist/{fid}"),
    ("GET", "/runs/{rid}/review"),
    ("POST", "/runs/{rid}/decisions"),
    ("POST", "/runs/{rid}:resume-after-supplement"),
    ("GET", "/runs/{rid}/report-draft"),
    ("PUT", "/runs/{rid}/report-draft"),
    ("POST", "/runs/{rid}:publish"),
    ("GET", "/reports"),
    ("GET", "/publications/{pubid}"),
    ("GET", "/history"),
    ("GET", "/runs/{rid}/audit"),
]
UNPROTECTED = {("POST", "/auth/login"), ("GET", "/health")}

# Minimal valid bodies so validation passes and the stub body runs.
RUN_BODY = {
    "project_id": RID,
    "period": {"start": "2025-04-01", "end": "2026-03-31"},
    "reference_date": "2025-12-31",
    # Fields removed by D-32 that clients may still send; they must not cause a 422.
    "mode": "mock",
    "apply_mock_defaults": True,
}
BODIES: dict[tuple[str, str], dict[str, object]] = {
    ("POST", "/runs/{rid}:publish"): {"comment": "ok", "follow_ups": [{"item": "x"}]},
    ("POST", "/auth/login"): {"email": "a@b.c", "password": "x"},
    ("POST", "/uploads"): {"project_id": RID, "filename": "a.pdf", "size": 10, "mime": "x/y"},
    ("POST", "/projects/{pid}/documents"): {
        "upload_id": RID,
        "role": "license",
        "folder": "f",
        "title": "t",
        "version_label": "v1",
        "language": "en",
        "is_mock": False,
        "redistributable": True,
    },
    ("POST", "/runs:preview"): RUN_BODY,
    ("POST", "/runs"): RUN_BODY,
    ("PUT", "/runs/{rid}/checklist/{fid}"): {"status": "agreed", "note": "ok"},
    ("POST", "/runs/{rid}/decisions"): {"decisions": [{"action": "approve", "reason": "ok"}]},
    ("PUT", "/runs/{rid}/report-draft"): {"sections": []},
}

# Implemented endpoints: health, A-04 login and me (test_auth.py); F-02 projects, documents,
# uploads and page images (test_documents.py, test_projects.py); F-03 run, finding and report
# reads (test_runs_read.py).
IMPLEMENTED = {
    ("GET", "/health"),
    ("POST", "/auth/login"),
    ("GET", "/me"),
    ("GET", "/projects"),
    ("GET", "/projects/{pid}"),
    ("GET", "/projects/{pid}/documents"),
    ("POST", "/uploads"),
    ("POST", "/projects/{pid}/documents"),
    ("GET", "/documents/{did}"),
    ("GET", "/document-versions/{vid}/pages/{n}"),
    ("GET", "/document-versions/{vid}/clauses"),
    ("GET", "/projects/{pid}/rules"),
    ("GET", "/rule-versions/{rvid}"),
    ("GET", "/projects/{pid}/mappings"),
    ("GET", "/runs"),
    ("POST", "/runs:preview"),
    ("POST", "/runs"),
    ("GET", "/runs/{rid}"),
    ("GET", "/runs/{rid}/findings"),
    ("GET", "/findings/{fid}"),
    ("GET", "/runs/{rid}/checklist"),
    ("PUT", "/runs/{rid}/checklist/{fid}"),
    ("GET", "/runs/{rid}/review"),
    ("POST", "/runs/{rid}/decisions"),
    ("POST", "/runs/{rid}:resume-after-supplement"),
    ("GET", "/runs/{rid}/report-draft"),
    ("PUT", "/runs/{rid}/report-draft"),
    ("POST", "/runs/{rid}:publish"),
    ("GET", "/reports"),
    ("GET", "/publications/{pubid}"),
    ("GET", "/history"),
    ("GET", "/runs/{rid}/audit"),
}
STUBS = [e for e in P1_ENDPOINTS if e not in IMPLEMENTED]


def _url(path: str) -> str:
    out = path
    for name in ("pid", "did", "vid", "rvid", "rid", "fid", "pubid"):
        out = out.replace("{" + name + "}", str(uuid.UUID(RID)))
    return "/v1" + out.replace("{n}", "1")


def _call(client: TestClient, auth: dict[str, str], method: str, path: str) -> Response:
    body = BODIES.get((method, path))
    return client.request(method, _url(path), json=body, headers=auth)


def test_all_p1_endpoints_are_in_openapi(client: TestClient) -> None:
    spec = client.get("/openapi.json").json()
    for method, path in P1_ENDPOINTS:
        assert method.lower() in spec["paths"].get("/v1" + path, {}), (method, path)
    assert len(P1_ENDPOINTS) == 32


@pytest.mark.parametrize(("method", "path"), STUBS)
def test_stub_returns_501_in_error_shape(
    client: TestClient, auth: dict[str, str], method: str, path: str
) -> None:
    resp = _call(client, auth, method, path)
    assert resp.status_code == 501
    error = resp.json()["error"]
    assert error["code"] == "NOT_IMPLEMENTED"
    assert set(error) == {"code", "message", "details"}
    assert error["details"]["endpoint"] == f"{method} {path}"


def test_health_still_works(client: TestClient) -> None:
    assert client.get("/v1/health").json()["status"] == "ok"


def test_bearer_required_in_openapi_except_login_and_health(client: TestClient) -> None:
    spec = client.get("/openapi.json").json()
    for method, path in P1_ENDPOINTS:
        op = spec["paths"]["/v1" + path][method.lower()]
        if (method, path) in UNPROTECTED:
            assert not op.get("security"), (method, path)
        else:
            assert op.get("security"), (method, path)
    assert spec["components"]["securitySchemes"]["HTTPBearer"]["scheme"] == "bearer"


def test_colon_paths_hit_their_own_routes(client: TestClient, auth: dict[str, str]) -> None:
    # Implemented: an unknown run answers its own 404, not the generic one for unknown paths.
    resp = _call(client, auth, "POST", "/runs/{rid}:resume-after-supplement")
    assert resp.json()["error"]["code"] == "RUN_NOT_FOUND"
    resp = _call(client, auth, "POST", "/runs/{rid}:publish")  # operator: refused before the run
    assert resp.status_code == 403
    # A colon suffix is never swallowed by GET /runs/{rid}.
    resp = client.get(f"/v1/runs/{RID}:publish", headers=auth)
    assert resp.status_code in (404, 405)
    assert "error" in resp.json()


def test_validation_error_uses_error_shape(client: TestClient) -> None:
    resp = client.post("/v1/auth/login", json={"email": "a@b.c"})
    assert resp.status_code == 422
    error = resp.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert error["details"]["errors"]


def test_empty_decision_reason_is_422(client: TestClient, reviewer_auth: dict[str, str]) -> None:
    body = {"decisions": [{"action": "approve", "reason": ""}]}
    resp = client.post(f"/v1/runs/{RID}/decisions", json=body, headers=reviewer_auth)
    assert resp.status_code == 422


def test_unknown_route_uses_error_shape(client: TestClient) -> None:
    resp = client.get("/v1/nope")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "NOT_FOUND"


def test_evidence_union_discriminates_on_kind() -> None:
    from pydantic import TypeAdapter

    from covlens.api.schemas.common import CalcEvidence, ClauseEvidence, Evidence

    adapter = TypeAdapter(Evidence)
    calc = adapter.validate_python(
        {
            "kind": "calc",
            "evidence_id": "calc:1",
            "formula_id": "vl.availability.v1",
            "result": 0.8671,
        }
    )
    assert isinstance(calc, CalcEvidence)
    clause = adapter.validate_python(
        {
            "kind": "clause",
            "evidence_id": "clause:v:SC4",
            "document_title": "VL-10",
            "version_label": "2025-07-11",
            "clause_no": "SC4",
            "excerpt": "...",
            "translation_status": "check_failed",
        }
    )
    assert isinstance(clause, ClauseEvidence)
    with pytest.raises(ValueError):
        adapter.validate_python({"kind": "bogus", "evidence_id": "x"})


@pytest.mark.parametrize(("method", "path"), STUBS)
def test_stub_without_token_is_401_not_501(client: TestClient, method: str, path: str) -> None:
    resp = _call(client, {}, method, path)
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "AUTH_REQUIRED"
