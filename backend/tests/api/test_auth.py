"""A-04: login, JWT, get_current_user, require_role, seed."""

import datetime as dt
import logging
import uuid

import jwt
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from covlens.api.auth import hash_password, issue_token, verify_password
from covlens.api.security import require_role
from covlens.db import seed as seed_module
from covlens.db.models.accounts import Project, User
from covlens.domain.types import Role
from covlens.settings import get_settings

# Keep in sync with conftest.py (tests/ is not an importable package).
PASSWORD = "correct-horse-battery"
OPERATOR_EMAIL = "operator@example.test"

SEED_ENV = {
    "SEED_OPERATOR_EMAIL": "Seed.Operator@Example.test ",
    "SEED_OPERATOR_PASSWORD": "seed-op-pw-1",
    "SEED_REVIEWER_EMAIL": "seed.reviewer@example.test",
    "SEED_REVIEWER_PASSWORD": "seed-rev-pw-1",
}


def _login(client: TestClient, email: str, password: str) -> object:
    return client.post("/v1/auth/login", json={"email": email, "password": password})


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# --- login ---------------------------------------------------------------------------------


def test_login_success_returns_token_and_user(client: TestClient, users: dict[Role, User]) -> None:
    resp = _login(client, OPERATOR_EMAIL, PASSWORD)
    assert resp.status_code == 200  # type: ignore[attr-defined]
    body = resp.json()  # type: ignore[attr-defined]
    assert body["user"] == {
        "id": str(users[Role.OPERATOR].id),
        "email": OPERATOR_EMAIL,
        "display_name": "Op",
        "role": "operator",
    }
    claims = jwt.decode(body["token"], get_settings().jwt_secret.get_secret_value(), ["HS256"])
    assert claims["sub"] == str(users[Role.OPERATOR].id)
    assert claims["role"] == "operator"
    assert claims["exp"] - claims["iat"] == get_settings().jwt_ttl_hours * 3600


def test_login_normalizes_email(client: TestClient, users: dict[Role, User]) -> None:
    resp = _login(client, f"  {OPERATOR_EMAIL.upper()} ", PASSWORD)
    assert resp.status_code == 200  # type: ignore[attr-defined]


def test_wrong_password_and_unknown_email_give_identical_401(
    client: TestClient, users: dict[Role, User]
) -> None:
    wrong = _login(client, OPERATOR_EMAIL, "not-the-password")
    unknown = _login(client, "nobody@example.test", PASSWORD)
    assert wrong.status_code == unknown.status_code == 401  # type: ignore[attr-defined]
    assert wrong.json() == unknown.json()  # type: ignore[attr-defined]
    error = wrong.json()["error"]  # type: ignore[attr-defined]
    assert error["code"] == "INVALID_CREDENTIALS"
    assert set(error) == {"code", "message", "details"}


def test_unknown_email_still_verifies_a_hash(
    client: TestClient, users: dict[Role, User], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    import covlens.api.routes.system as system

    monkeypatch.setattr(system, "verify_against_dummy", lambda pw: calls.append(pw))
    _login(client, "nobody@example.test", PASSWORD)
    assert calls == [PASSWORD]


def test_password_hash_is_argon2_and_verifies() -> None:
    hashed = hash_password("pw-1")
    assert hashed.startswith("$argon2")
    assert verify_password(hashed, "pw-1")
    assert not verify_password(hashed, "pw-2")
    assert not verify_password("not-a-hash", "pw-1")


# --- protected paths -----------------------------------------------------------------------


def test_protected_path_without_token_is_401(client: TestClient, users: dict[Role, User]) -> None:
    for path in ("/v1/me", "/v1/projects", "/v1/runs"):
        resp = client.get(path)
        assert resp.status_code == 401, path
        assert resp.json()["error"]["code"] == "AUTH_REQUIRED"
        assert set(resp.json()["error"]) == {"code", "message", "details"}


def test_non_bearer_scheme_is_401(client: TestClient, users: dict[Role, User]) -> None:
    resp = client.get("/v1/me", headers={"Authorization": "Basic abc"})
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "AUTH_REQUIRED"


def test_garbage_token_is_401(client: TestClient, users: dict[Role, User]) -> None:
    resp = client.get("/v1/me", headers=_bearer("not.a.jwt"))
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "INVALID_TOKEN"


def test_wrong_signature_is_401(client: TestClient, users: dict[Role, User]) -> None:
    forged = jwt.encode(
        {
            "sub": str(users[Role.OPERATOR].id),
            "role": "operator",
            "iat": int(dt.datetime.now(dt.UTC).timestamp()),
            "exp": int(dt.datetime.now(dt.UTC).timestamp()) + 3600,
        },
        "some-other-secret-that-is-long-enough-32b",
        algorithm="HS256",
    )
    resp = client.get("/v1/me", headers=_bearer(forged))
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "INVALID_TOKEN"


def test_expired_token_is_401_with_expired_code(
    client: TestClient, users: dict[Role, User]
) -> None:
    long_ago = dt.datetime.now(dt.UTC) - dt.timedelta(hours=13)
    token = issue_token(get_settings(), users[Role.OPERATOR].id, Role.OPERATOR, now=long_ago)
    resp = client.get("/v1/me", headers=_bearer(token))
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "TOKEN_EXPIRED"


def test_token_just_inside_ttl_is_accepted(client: TestClient, users: dict[Role, User]) -> None:
    recent = dt.datetime.now(dt.UTC) - dt.timedelta(hours=11, minutes=55)
    token = issue_token(get_settings(), users[Role.OPERATOR].id, Role.OPERATOR, now=recent)
    assert client.get("/v1/me", headers=_bearer(token)).status_code == 200


def test_token_for_deleted_user_is_401(
    client: TestClient, users: dict[Role, User], auth: dict[str, str], db: Session
) -> None:
    assert client.get("/v1/me", headers=auth).status_code == 200
    db.delete(db.get(User, users[Role.OPERATOR].id))
    db.commit()
    resp = client.get("/v1/me", headers=auth)
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "INVALID_TOKEN"


def test_token_for_unknown_user_id_is_401(client: TestClient, users: dict[Role, User]) -> None:
    token = issue_token(get_settings(), uuid.uuid4(), Role.OPERATOR)
    assert client.get("/v1/me", headers=_bearer(token)).status_code == 401


def test_database_role_wins_over_token_role(
    client: TestClient, users: dict[Role, User], db: Session
) -> None:
    # Token says reviewer, row says operator: /me must report the row.
    token = issue_token(get_settings(), users[Role.OPERATOR].id, Role.REVIEWER)
    resp = client.get("/v1/me", headers=_bearer(token))
    assert resp.json()["role"] == "operator"


def test_me_returns_current_user(
    client: TestClient, users: dict[Role, User], auth: dict[str, str]
) -> None:
    resp = client.get("/v1/me", headers=auth)
    assert resp.status_code == 200
    assert resp.json() == {
        "id": str(users[Role.OPERATOR].id),
        "email": OPERATOR_EMAIL,
        "display_name": "Op",
        "role": "operator",
    }
    assert "password" not in resp.text


# --- require_role --------------------------------------------------------------------------


@pytest.fixture
def role_client(app: FastAPI, client: TestClient) -> TestClient:
    @app.get("/_test/operator", dependencies=[Depends(require_role(Role.OPERATOR))])
    async def operator_only() -> dict[str, str]:
        return {"ok": "operator"}

    @app.get("/_test/reviewer", dependencies=[Depends(require_role(Role.REVIEWER))])
    async def reviewer_only() -> dict[str, str]:
        return {"ok": "reviewer"}

    return client


def _token(users: dict[Role, User], role: Role) -> dict[str, str]:
    return _bearer(issue_token(get_settings(), users[role].id, role))


def test_require_role_rejects_other_role_with_403(
    role_client: TestClient, users: dict[Role, User]
) -> None:
    resp = role_client.get("/_test/reviewer", headers=_token(users, Role.OPERATOR))
    assert resp.status_code == 403
    error = resp.json()["error"]
    assert error["code"] == "INSUFFICIENT_ROLE"
    assert set(error) == {"code", "message", "details"}


def test_require_role_accepts_matching_role(
    role_client: TestClient, users: dict[Role, User]
) -> None:
    resp = role_client.get("/_test/reviewer", headers=_token(users, Role.REVIEWER))
    assert resp.status_code == 200
    resp = role_client.get("/_test/operator", headers=_token(users, Role.OPERATOR))
    assert resp.status_code == 200


def test_reviewer_has_operator_permissions(
    role_client: TestClient, users: dict[Role, User]
) -> None:
    # 05 §1: the reviewer holds every operator permission.
    resp = role_client.get("/_test/operator", headers=_token(users, Role.REVIEWER))
    assert resp.status_code == 200


def test_require_role_without_token_is_401(role_client: TestClient) -> None:
    assert role_client.get("/_test/operator").status_code == 401


# --- logs ----------------------------------------------------------------------------------


def test_password_and_token_never_reach_logs(
    client: TestClient, users: dict[Role, User], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    ok = _login(client, OPERATOR_EMAIL, PASSWORD)
    token = ok.json()["token"]  # type: ignore[attr-defined]
    _login(client, OPERATOR_EMAIL, "wrong-password-value")
    client.get("/v1/me", headers=_bearer(token))
    client.get("/v1/me", headers=_bearer("tampered." + token))
    dumped = caplog.text + " ".join(str(r.__dict__) for r in caplog.records)
    for secret in (
        PASSWORD,
        "wrong-password-value",
        token,
        get_settings().jwt_secret.get_secret_value(),
    ):
        assert secret not in dumped
    assert OPERATOR_EMAIL not in dumped


# --- seed ----------------------------------------------------------------------------------


def _counts(db: Session) -> tuple[int, int]:
    return (
        db.scalar(select(func.count()).select_from(User)) or 0,
        db.scalar(select(func.count()).select_from(Project)) or 0,
    )


def test_seed_creates_two_users_and_two_projects_and_is_idempotent(db: Session) -> None:
    first = seed_module.seed(db, SEED_ENV)
    assert _counts(db) == (2, 2)
    assert any("created" in line for line in first)
    second = seed_module.seed(db, SEED_ENV)
    assert _counts(db) == (2, 2)
    assert all("already exists" in line for line in second)
    users = {u.role: u for u in db.scalars(select(User))}
    assert users["operator"].email == "seed.operator@example.test"
    assert users["reviewer"].email == "seed.reviewer@example.test"
    projects = {p.code: p for p in db.scalars(select(Project))}
    assert projects["VL"].config_key == "vl"
    assert projects["AT"].config_key == "at"
    assert not projects["VL"].auto_publish


def test_seed_output_has_no_passwords(db: Session) -> None:
    out = " ".join(seed_module.seed(db, SEED_ENV))
    assert "seed-op-pw-1" not in out
    assert "seed-rev-pw-1" not in out


def test_seeded_user_can_log_in(client: TestClient, db: Session) -> None:
    seed_module.seed(db, SEED_ENV)
    resp = _login(client, "seed.operator@example.test", "seed-op-pw-1")
    assert resp.status_code == 200  # type: ignore[attr-defined]


def test_seed_keeps_existing_password_unless_asked(db: Session) -> None:
    seed_module.seed(db, SEED_ENV)
    changed = {**SEED_ENV, "SEED_OPERATOR_PASSWORD": "another-pw-2"}
    seed_module.seed(db, changed)
    user = db.scalar(select(User).where(User.role == "operator"))
    assert user is not None
    db.refresh(user)
    assert verify_password(user.password_hash, "seed-op-pw-1")
    seed_module.seed(db, changed, reset_passwords=True)
    db.refresh(user)
    assert verify_password(user.password_hash, "another-pw-2")


def test_seed_fails_without_env_and_names_the_variables(db: Session) -> None:
    env = {k: v for k, v in SEED_ENV.items() if k != "SEED_REVIEWER_PASSWORD"}
    with pytest.raises(seed_module.SeedError, match="SEED_REVIEWER_PASSWORD"):
        seed_module.seed(db, env)
    assert _counts(db) == (0, 0)


def test_seed_main_exits_nonzero_without_passwords(
    db: Session,
    test_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    for name in SEED_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DATABASE_URL", test_database_url)
    get_settings.cache_clear()
    try:
        assert seed_module.main([]) == 1
    finally:
        get_settings.cache_clear()
    err = capsys.readouterr().err
    assert "SEED_OPERATOR_PASSWORD" in err
    assert _counts(db) == (0, 0)
