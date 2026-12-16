"""API tests run against a real PostgreSQL (TEST_DATABASE_URL), like tests/db."""

import logging
import os
from collections.abc import Iterator
from pathlib import Path

import boto3
import pytest
from alembic import command
from alembic.config import Config
from botocore.exceptions import ClientError
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from covlens.api.auth import hash_password, issue_token
from covlens.api.main import create_app
from covlens.db.models.accounts import Project, User
from covlens.db.session import make_sync_engine
from covlens.domain.types import Role
from covlens.settings import get_settings
from covlens.storage.s3 import S3Storage

DEFAULT_TEST_URL = "postgresql+psycopg://covlens:covlens@localhost:5432/covlens_test"
BACKEND_DIR = Path(__file__).resolve().parents[2]
PASSWORD = "correct-horse-battery"
OPERATOR_EMAIL = "operator@example.test"
REVIEWER_EMAIL = "reviewer@example.test"


def _database_url() -> str:
    return os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_URL)


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    eng = make_sync_engine(_database_url())
    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    with eng.begin() as conn:
        cfg = Config(str(BACKEND_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")
    yield eng
    eng.dispose()


@pytest.fixture(scope="session")
def test_database_url() -> str:
    return _database_url()


@pytest.fixture(scope="session")
def password_hash() -> str:
    # Hashing is deliberately slow; do it once.
    return hash_password(PASSWORD)


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE users, projects CASCADE"))
    with Session(engine, expire_on_commit=False) as session:
        yield session


@pytest.fixture
def users(db: Session, password_hash: str) -> dict[Role, User]:
    made = {
        Role.OPERATOR: User(
            email=OPERATOR_EMAIL,
            password_hash=password_hash,
            role="operator",
            display_name="Op",
        ),
        Role.REVIEWER: User(
            email=REVIEWER_EMAIL,
            password_hash=password_hash,
            role="reviewer",
            display_name="Rev",
        ),
    }
    db.add_all(made.values())
    db.commit()
    return made


@pytest.fixture
def app() -> FastAPI:
    # create_app() reconfigures root logging; keep the test session's handlers (caplog).
    root = logging.getLogger()
    saved, level = list(root.handlers), root.level
    try:
        return create_app()
    finally:
        root.handlers[:] = saved
        root.setLevel(level)


@pytest.fixture
def client(app: FastAPI, db: Session) -> Iterator[TestClient]:
    url = _database_url()
    # NullPool: no connection outlives the event loop that opened it.
    async_engine = create_async_engine(url, poolclass=NullPool)
    app.state.session_factory = async_sessionmaker(async_engine, expire_on_commit=False)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def auth(users: dict[Role, User]) -> dict[str, str]:
    """Valid operator Authorization header."""
    token = issue_token(get_settings(), users[Role.OPERATOR].id, Role.OPERATOR)
    return {"Authorization": f"Bearer {token}"}


# --- F-02: S3 and projects --------------------------------------------------------------------

S3_TEST_BUCKET = "covlens-test"


@pytest.fixture(scope="session")
def storage() -> S3Storage:
    """Real S3-compatible server (MinIO in CI, moto locally). No skipping."""
    endpoint = os.environ.get("S3_ENDPOINT_URL")
    if not endpoint:
        pytest.fail(
            "S3_ENDPOINT_URL is not set. Point it at a local MinIO/moto server, e.g. "
            "S3_ENDPOINT_URL=http://localhost:9000 AWS_ACCESS_KEY_ID=minioadmin "
            "AWS_SECRET_ACCESS_KEY=minioadmin"
        )
    client = boto3.client("s3", endpoint_url=endpoint, region_name="us-east-1")
    try:
        client.head_bucket(Bucket=S3_TEST_BUCKET)
    except ClientError:
        client.create_bucket(Bucket=S3_TEST_BUCKET)
    return S3Storage(bucket=S3_TEST_BUCKET, endpoint_url=endpoint, region="us-east-1")


@pytest.fixture
def reviewer_auth(users: dict[Role, User]) -> dict[str, str]:
    token = issue_token(get_settings(), users[Role.REVIEWER].id, Role.REVIEWER)
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def project(db: Session) -> Project:
    row = Project(code="VL", name="Viking Link", language="en", config_key="vl")
    db.add(row)
    db.commit()
    return row
