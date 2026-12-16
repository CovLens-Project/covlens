"""Follow-up endpoints (05 §2, P2): contract stubs, role check and close-needs-note validation."""

from fastapi.testclient import TestClient

FUID = "00000000-0000-4000-8000-000000000001"


def test_follow_up_paths_are_in_openapi(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    assert "get" in paths["/v1/follow-ups"]
    assert {"get", "patch"} <= set(paths["/v1/follow-ups/{fuid}"])


def test_list_and_detail_are_stubs_for_any_role(client: TestClient, auth: dict[str, str]) -> None:
    for url in ("/v1/follow-ups?status=open&overdue=true", f"/v1/follow-ups/{FUID}"):
        resp = client.get(url, headers=auth)
        assert resp.status_code == 501
        assert resp.json()["error"]["code"] == "NOT_IMPLEMENTED"


def test_patch_is_reviewer_only(
    client: TestClient, auth: dict[str, str], reviewer_auth: dict[str, str]
) -> None:
    body = {"owner": "자산운용팀"}
    assert client.patch(f"/v1/follow-ups/{FUID}", json=body, headers=auth).status_code == 403
    resp = client.patch(f"/v1/follow-ups/{FUID}", json=body, headers=reviewer_auth)
    assert resp.status_code == 501


def test_closing_without_note_is_rejected(
    client: TestClient, reviewer_auth: dict[str, str]
) -> None:
    resp = client.patch(f"/v1/follow-ups/{FUID}", json={"status": "done"}, headers=reviewer_auth)
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "VALIDATION_ERROR"
