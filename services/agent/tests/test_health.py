from fastapi.testclient import TestClient

from covlens.api.main import create_app


def test_health_ok() -> None:
    client = TestClient(create_app())
    resp = client.get("/v1/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
