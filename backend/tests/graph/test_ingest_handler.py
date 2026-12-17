# ruff: noqa: F811  (fixtures imported from test_prep are used by name)
"""D-03: the `document.ingest` job handler (02 §3, 03 §4.2) with fake LLM, fake embedder, S3."""

import uuid
from typing import Any

from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.domain.types import JobKind
from covlens.graph.deps import NodeDeps
from covlens.graph.ingest_handler import NODE, make_ingest_handlers
from covlens.graph.nodes import index_clauses
from covlens.llm.calllog import InMemoryCallLog
from covlens.settings import get_settings
from covlens.storage.s3 import S3Storage
from covlens.worker.__main__ import build_handlers
from covlens.worker.loop import Worker
from covlens.worker.queue import MAX_ATTEMPTS, JobQueue

from .test_prep import (  # noqa: F401  (fixtures)
    CSV,
    EN_LINES,
    PDF,
    Scripted,
    World,
    backend,
    call_node,
    deps,
    log,
    model_bytes,
    pdf_bytes,
    storage,
    world,
)

# Own text: translations are cached by text hash, so sharing ES_LINES would let this test
# decide whether test_prep's translation test sees a cache hit.
ES_INGEST_LINES = [
    "cláusula 1 MOCK El titular enviará el informe cada trimestre.",
    "cláusula 2 MOCK Las actas se conservan durante 7 años.",
]

Sessions = async_sessionmaker[AsyncSession]


def _status(world: World, version: uuid.UUID) -> str:
    return str(world.scalar("SELECT ingest_status FROM document_versions WHERE id = :v", v=version))


def _clauses(world: World, version: uuid.UUID) -> int:
    return int(
        world.scalar("SELECT count(*) FROM clauses WHERE document_version_id = :v", v=version)
    )


async def _enqueue_and_process(
    sessions: Sessions, deps: NodeDeps, version: uuid.UUID, *, times: int = 1
) -> list[str]:
    """Enqueue one job, then claim and process until it is no longer queued."""
    queue = JobQueue(sessions)
    worker = Worker(queue, get_settings(), build_handlers(None, sessions, deps))  # type: ignore[arg-type]
    await queue.enqueue(JobKind.DOCUMENT_INGEST, {"document_version_id": str(version)})
    statuses: list[str] = []
    for _ in range(times):
        job = await queue.claim_one()
        assert job is not None
        await worker.process(job)
        async with sessions() as session:
            row = await session.execute(
                text("SELECT status FROM jobs WHERE id = :j"), {"j": job.id}
            )
            statuses.append(row.scalar_one())
    return statuses


async def test_text_version_is_indexed_at_registration(
    world: World, sessions: Sessions, deps: NodeDeps, backend: Scripted, log: InMemoryCallLog
) -> None:
    version = world.add("contract", "MOCK_contract.pdf", pdf_bytes(EN_LINES), PDF)
    assert await _enqueue_and_process(sessions, deps, version) == ["done"]

    clauses = _clauses(world, version)
    assert clauses >= 2
    assert _status(world, version) == "done"
    assert (
        world.scalar(
            "SELECT count(*) FROM clause_chunks WHERE clause_id IN "
            "(SELECT id FROM clauses WHERE document_version_id = :v)",
            v=version,
        )
        >= clauses
    )
    assert (
        world.scalar(
            "SELECT count(*) FROM clause_labels WHERE source = 'llm' AND clause_id IN "
            "(SELECT id FROM clauses WHERE document_version_id = :v)",
            v=version,
        )
        == clauses
    )
    # LLM calls are logged outside any run, under the handler's node name.
    assert log.records and all(r.run_id is None and r.node == NODE for r in log.records)


async def test_foreign_language_version_is_translated(
    migrated_engine: Engine, storage: S3Storage, sessions: Sessions, deps: NodeDeps,
    backend: Scripted,
) -> None:  # fmt: skip
    at = World(migrated_engine, storage, config_key="at")
    version = at.add(
        "contract", "MOCK_contrato.pdf", pdf_bytes(ES_INGEST_LINES), PDF, language="es"
    )
    await _enqueue_and_process(sessions, deps, version)
    assert "translate_clauses" in backend.tasks()
    assert (
        at.scalar(
            "SELECT count(*) FROM clause_translations WHERE text_hash IN "
            "(SELECT text_hash FROM clauses WHERE document_version_id = :v)",
            v=version,
        )
        >= 1
    )


async def test_same_job_twice_reuses_and_a_run_finds_it_indexed(
    world: World, sessions: Sessions, deps: NodeDeps, backend: Scripted
) -> None:
    version = world.add("contract", "MOCK_contract.pdf", pdf_bytes(EN_LINES), PDF)
    await _enqueue_and_process(sessions, deps, version)
    clauses, calls = _clauses(world, version), len(backend.requests)

    assert await _enqueue_and_process(sessions, deps, version) == ["done"]
    assert _status(world, version) == "done"  # a reused version does not stay running
    assert _clauses(world, version) == clauses
    assert len(backend.requests) == calls  # no further LLM call

    run_id, input_set = world.run()
    result = await call_node(index_clauses, world.state(run_id, input_set), sessions, deps)
    prep = result["prep"]["clauses"]
    assert (prep["work"], prep["reuse"]) == (0, 1)
    assert len(backend.requests) == calls


async def test_non_text_role_and_format_become_done_without_clauses(
    world: World, sessions: Sessions, deps: NodeDeps, backend: Scripted
) -> None:
    model = world.add("model", "MOCK_model.xlsx", model_bytes([("Capacity", 10.0, "MW")]), "x/y")
    actuals = world.add("actuals", "MOCK_actuals.csv", b"a,b\n1,2\n", CSV)
    xlsx_contract = world.add("contract", "MOCK_c.xlsx", b"not text", "x/y")
    for version in (model, actuals, xlsx_contract):
        assert await _enqueue_and_process(sessions, deps, version) == ["done"]
        assert _status(world, version) == "done"
        assert _clauses(world, version) == 0
    assert backend.requests == []


async def test_failure_retries_then_marks_the_version_failed(
    world: World, sessions: Sessions, deps: NodeDeps
) -> None:
    bad = world.add("contract", "MOCK_broken.pdf", b"%PDF- this is not a pdf", PDF)
    queue = JobQueue(sessions)
    worker = Worker(queue, get_settings(), build_handlers(None, sessions, deps))  # type: ignore[arg-type]
    await queue.enqueue(JobKind.DOCUMENT_INGEST, {"document_version_id": str(bad)})
    for attempt in range(1, MAX_ATTEMPTS + 1):
        job = await queue.claim_one()
        assert job is not None and job.attempts == attempt
        await worker.process(job)
        # While attempts remain the version is not failed yet.
        assert _status(world, bad) == ("failed" if attempt == MAX_ATTEMPTS else "running")
    assert await queue.claim_one() is None
    assert _clauses(world, bad) == 0


async def test_registry_has_all_three_job_kinds() -> None:
    handlers: Any = build_handlers(object(), object(), NodeDeps())  # type: ignore[arg-type]
    assert {JobKind.RUN_START, JobKind.RUN_RESUME, JobKind.DOCUMENT_INGEST} <= set(handlers)
    assert set(make_ingest_handlers(object(), NodeDeps(), max_attempts=1)) == {  # type: ignore[arg-type]
        JobKind.DOCUMENT_INGEST,
        JobKind.CLAUSE_TRANSLATE,
    }
    assert set(handlers) == set(JobKind)  # an enqueued kind without a handler would fail (I-47)
