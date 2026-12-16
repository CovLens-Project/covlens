"""End-to-end fixtures: real PostgreSQL, real S3-compatible server, the real API app and the
real graph nodes. Nothing here stubs a node (see `harness.py`)."""

import logging
import os
import uuid
from collections.abc import AsyncIterator, Iterator

import boto3
import pytest
from botocore.exceptions import ClientError
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from covlens.api.auth import issue_token
from covlens.api.main import create_app
from covlens.api.routes.uploads import get_storage
from covlens.db.session import make_async_engine, make_async_session_factory, make_sync_engine
from covlens.domain.types import Role
from covlens.graph.deps import NodeDeps
from covlens.graph.nodes import NodeFn
from covlens.graph.runner import open_runner
from covlens.ingest.text import derived_text_key
from covlens.llm.calllog import InMemoryCallLog
from covlens.search.embedder import FakeEmbedder
from covlens.settings import get_settings
from covlens.storage.s3 import S3Storage
from db.conftest import get_test_database_url, reset_schema, upgrade

from .harness import Pipe
from .scripted_llm import ScriptedBackend

BUCKET = "covlens-test"


@pytest.fixture(scope="session")
def e2e_engine() -> Iterator[Engine]:
    eng = make_sync_engine(get_test_database_url())
    reset_schema(eng)
    upgrade(eng)
    yield eng
    eng.dispose()


@pytest.fixture(scope="session")
def e2e_storage() -> S3Storage:
    endpoint = os.environ.get("S3_ENDPOINT_URL")
    if not endpoint:
        pytest.fail("S3_ENDPOINT_URL is not set (see tests/storage/conftest.py)")
    client = boto3.client("s3", endpoint_url=endpoint, region_name="us-east-1")
    try:
        client.head_bucket(Bucket=BUCKET)
    except ClientError:
        client.create_bucket(Bucket=BUCKET)
    return S3Storage(bucket=BUCKET, endpoint_url=endpoint, region="us-east-1")


@pytest.fixture
def users(e2e_engine: Engine) -> dict[str, uuid.UUID]:
    """A clean database with one operator and one reviewer (the roles of 05 §1)."""
    with e2e_engine.begin() as conn:
        conn.execute(text("TRUNCATE users, projects, jobs, audit_events CASCADE"))
        made = {}
        for role in ("operator", "reviewer"):
            made[role] = conn.execute(
                text(
                    "INSERT INTO users (email, password_hash, role, display_name) "
                    "VALUES (:e, 'h', :r, :r) RETURNING id"
                ),
                {"e": f"{role}@example.test", "r": role},
            ).scalar_one()
    return made


@pytest.fixture
def app(e2e_storage: S3Storage) -> Iterator[FastAPI]:
    # create_app() reconfigures root logging; keep the test session's handlers (caplog).
    root = logging.getLogger()
    saved, level = list(root.handlers), root.level
    try:
        application = create_app()
    finally:
        root.handlers[:] = saved
        root.setLevel(level)
    application.dependency_overrides[get_storage] = lambda: e2e_storage
    yield application
    application.dependency_overrides.clear()


@pytest.fixture
def client(app: FastAPI, users: dict[str, uuid.UUID]) -> Iterator[TestClient]:
    # NullPool: no connection outlives the event loop that opened it.
    engine = create_async_engine(get_test_database_url(), poolclass=NullPool)
    app.state.session_factory = async_sessionmaker(engine, expire_on_commit=False)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def node_overrides() -> dict[str, NodeFn]:
    """Real nodes only. A test module overrides this fixture to replace one, and says why."""
    return {}


@pytest.fixture
def backend() -> ScriptedBackend:
    return ScriptedBackend({}, {})


@pytest.fixture
async def pipe(
    e2e_engine: Engine,
    e2e_storage: S3Storage,
    client: TestClient,
    users: dict[str, uuid.UUID],
    backend: ScriptedBackend,
    node_overrides: dict[str, NodeFn],
) -> AsyncIterator[Pipe]:
    """The API and a real graph runner on the same database, with the fake LLM and embedder."""
    url = get_test_database_url()
    engine = make_async_engine(url)
    sessions = make_async_session_factory(engine)
    deps = NodeDeps(
        storage=e2e_storage,
        embedder=FakeEmbedder(),
        call_log=InMemoryCallLog(),
        llm_backend=backend,
    )
    settings = get_settings()
    tokens = {
        "operator": issue_token(settings, users["operator"], Role.OPERATOR),
        "reviewer": issue_token(settings, users["reviewer"], Role.REVIEWER),
    }
    try:
        async with open_runner(
            sessions,
            database_url=url,
            deps=deps,
            prep_retry_interval=0.01,
            node_overrides=node_overrides,
        ) as runner:
            yield Pipe(
                client=client,
                engine=e2e_engine,
                sessions=sessions,
                runner=runner,
                backend=backend,
                tokens=tokens,
                users=users,
                storage=e2e_storage,
                deps=deps,
            )
    finally:
        _delete_objects(e2e_engine, e2e_storage)
        await engine.dispose()


def _delete_objects(engine: Engine, storage: S3Storage) -> None:
    """Remove what the test put in the bucket: files, their text caches and the bundles."""
    with engine.connect() as conn:
        keys = [r[0] for r in conn.execute(text("SELECT s3_key FROM document_versions"))]
        keys += [
            derived_text_key(r[0])
            for r in conn.execute(text("SELECT sha256 FROM document_versions"))
        ]
        keys += [r[0] for r in conn.execute(text("SELECT s3_key FROM publications"))]
    for key in keys:
        storage.delete(key)
