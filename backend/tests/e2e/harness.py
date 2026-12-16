"""The pipeline under test: HTTP API -> job queue -> worker handler -> real graph nodes.

The tests act like the product does. They register files through `/uploads` and
`/projects/{id}/documents`, ask for a run with `POST /runs`, and drive the worker by hand:
`JobQueue.claim_one` then `Worker.process`, the same two calls the worker loop makes. Only the
LLM, the embedder (both fakes) and the clock of the worker loop are replaced.
"""

import datetime as dt
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.domain.types import JobKind
from covlens.graph.handlers import make_run_handlers
from covlens.graph.runner import GraphRunner
from covlens.settings import get_settings
from covlens.worker.loop import Worker
from covlens.worker.queue import ClaimedJob, JobQueue

from .scripted_llm import ScriptedBackend

Sessions = async_sessionmaker[AsyncSession]


class JobFailed(AssertionError):
    """A job the worker took did not end `done`: the test shows why instead of hanging."""


@dataclass
class Registered:
    document_id: uuid.UUID
    version_id: uuid.UUID
    s3_key: str


class Pipe:
    def __init__(
        self,
        *,
        client: TestClient,
        engine: Engine,
        sessions: Sessions,
        runner: GraphRunner,
        backend: ScriptedBackend,
        tokens: dict[str, str],
        users: dict[str, uuid.UUID],
        storage: Any,
    ) -> None:
        self.client = client
        self.engine = engine
        self.sessions = sessions
        self.runner = runner
        self.backend = backend
        self.tokens = tokens
        self.users = users
        self.storage = storage
        self.queue = JobQueue(sessions)
        handlers: dict[JobKind, Any] = {
            **make_run_handlers(runner),
            JobKind.DOCUMENT_INGEST: _no_ingest,
        }
        self.worker = Worker(self.queue, get_settings(), handlers)
        self.processed: list[str] = []
        self._upload_n = 0

    # --- HTTP -------------------------------------------------------------------------------

    def call(
        self,
        method: str,
        path: str,
        *,
        who: str = "operator",
        body: Any = None,
        expect: int | tuple[int, ...] = (200, 201, 202),
    ) -> Any:
        response = self.client.request(
            method,
            f"/v1{path}",
            json=body,
            headers={"Authorization": f"Bearer {self.tokens[who]}"},
        )
        allowed = (expect,) if isinstance(expect, int) else expect
        assert response.status_code in allowed, (
            f"{method} {path} -> {response.status_code}: {response.text[:400]}"
        )
        return response.json() if response.content else None

    # --- rows the product has no endpoint for -------------------------------------------------

    def make_project(
        self,
        code: str,
        *,
        config_key: str,
        capacity: tuple[int, str] | None = None,
        timezone: str | None = None,
        auto_publish: bool = False,
    ) -> uuid.UUID:
        # `POST /projects` always gives a project the generic config (D-34); a project with its
        # own config (`vl`, `at`) is set up by the seed, so the test does the same with SQL.
        with self.engine.begin() as conn:
            return conn.execute(  # type: ignore[no-any-return]
                text(
                    "INSERT INTO projects (code, name, language, config_key, capacity_value, "
                    "capacity_unit, timezone, auto_publish) VALUES (:c, :n, 'en', :k, :v, :u, "
                    ":tz, :a) RETURNING id"
                ),
                {
                    "c": code, "n": f"MOCK_{code}", "k": config_key,
                    "v": capacity[0] if capacity else None,
                    "u": capacity[1] if capacity else None,
                    "tz": timezone, "a": auto_publish,
                },
            ).scalar_one()  # fmt: skip

    def register(
        self,
        project_id: uuid.UUID,
        role: str,
        filename: str,
        data: bytes,
        mime: str,
        *,
        language: str = "en",
        title: str | None = None,
        document_id: uuid.UUID | None = None,
        version_label: str = "v1",
        valid_from: dt.date | None = None,
        valid_to: dt.date | None = None,
    ) -> Registered:
        upload = self.call(
            "POST",
            "/uploads",
            body={
                "project_id": str(project_id),
                "filename": filename,
                "size": len(data),
                "mime": mime,
            },
        )
        # A real PUT on the signed URL, as the browser does. `trust_env=False`: no proxy.
        put = httpx.put(upload["url"], content=data, headers=upload["headers"], trust_env=False)
        assert put.status_code == 200, f"signed PUT failed: {put.status_code}"
        version = self.call(
            "POST",
            f"/projects/{project_id}/documents",
            body={
                "upload_id": upload["upload_id"],
                "document_id": str(document_id) if document_id else None,
                "role": role,
                "folder": "MOCK",
                "title": title or filename,
                "version_label": version_label,
                "valid_from": valid_from.isoformat() if valid_from else None,
                "valid_to": valid_to.isoformat() if valid_to else None,
                "language": language,
                "is_mock": True,
                "redistributable": False,
            },
        )
        with self.engine.connect() as conn:
            key = conn.execute(
                text("SELECT s3_key FROM document_versions WHERE id = :v"), {"v": version["id"]}
            ).scalar_one()
        return Registered(uuid.UUID(version["document_id"]), uuid.UUID(version["id"]), key)

    def start_run(
        self,
        project_id: uuid.UUID,
        *,
        period: tuple[str, str],
        reference_date: str,
    ) -> uuid.UUID:
        created = self.call(
            "POST",
            "/runs",
            body={
                "project_id": str(project_id),
                "period": {"start": period[0], "end": period[1], "tz": "UTC"},
                "reference_date": reference_date,
            },
        )
        assert created["existing"] is False
        return uuid.UUID(created["run"]["id"])

    # --- the worker -------------------------------------------------------------------------

    async def pump(self, *, limit: int = 20) -> list[str]:
        """Take queued jobs one by one until the queue is empty, like the worker loop does."""
        done: list[str] = []
        for _ in range(limit):
            job = await self.queue.claim_one()
            if job is None:
                return done
            await self.worker.process(job)
            self._assert_done(job)
            done.append(job.kind)
            self.processed.append(job.kind)
        raise AssertionError(f"the queue did not empty after {limit} jobs: {done}")

    def _assert_done(self, job: ClaimedJob) -> None:
        with self.engine.connect() as conn:
            status, error = conn.execute(
                text("SELECT status, last_error FROM jobs WHERE id = :j"), {"j": job.id}
            ).one()
        if status != "done":
            raise JobFailed(f"{job.kind} job ended {status}: {error}")

    # --- the review stop and the publish stop ------------------------------------------------

    def check_all(self, run_id: uuid.UUID, *, status: str = "agreed") -> int:
        items = self.call("GET", f"/runs/{run_id}/checklist")["items"]
        for item in items:
            if item["status"] == "unchecked":
                self.call(
                    "PUT",
                    f"/runs/{run_id}/checklist/{item['finding_id']}",
                    who="reviewer",
                    body={"status": status, "note": "MOCK checked against the table"},
                )
        return len(items)

    def requests(
        self, run_id: uuid.UUID, kind: str | None = None, status: str = "pending"
    ) -> list[dict[str, Any]]:
        found = self.call("GET", f"/runs/{run_id}/review")["requests"]
        return [r for r in found if (kind is None or r["kind"] == kind) and r["status"] == status]

    def approve_all(
        self, run_id: uuid.UUID, kinds: tuple[str, ...] = ("rule", "mapping", "missing_type")
    ) -> list[dict[str, Any]]:
        """One `approve` per pending request of these kinds. Approving a missing-type question
        confirms that the documents have no such clause (D-43 (4))."""
        return [
            {"request_id": r["id"], "action": "approve", "reason": "MOCK matches the clause"}
            for r in self.requests(run_id)
            if r["kind"] in kinds
        ]

    def decide(
        self,
        run_id: uuid.UUID,
        decisions: list[dict[str, Any]],
        *,
        expect: int | tuple[int, ...] = 202,
    ) -> Any:
        return self.call(
            "POST", f"/runs/{run_id}/decisions", who="reviewer",
            body={"decisions": decisions}, expect=expect,
        )  # fmt: skip

    def publish(
        self, run_id: uuid.UUID, *, comment: str | None = None, follow_ups: list[Any] | None = None
    ) -> Any:
        return self.call(
            "POST", f"/runs/{run_id}:publish", who="reviewer",
            body={"comment": comment, "follow_ups": follow_ups or []},
        )  # fmt: skip

    def publication(self, run_id: uuid.UUID) -> dict[str, Any]:
        pub_id = self.scalar("SELECT id FROM publications WHERE run_id = :r", r=run_id)
        return self.call("GET", f"/publications/{pub_id}")  # type: ignore[no-any-return]

    # --- reads ------------------------------------------------------------------------------

    def scalar(self, sql: str, **params: Any) -> Any:
        with self.engine.connect() as conn:
            return conn.execute(text(sql), params).scalar_one()

    def rows(self, sql: str, **params: Any) -> list[Any]:
        with self.engine.connect() as conn:
            return list(conn.execute(text(sql), params).all())

    def status(self, run_id: uuid.UUID) -> str:
        return str(self.scalar("SELECT status FROM runs WHERE id = :r", r=run_id))

    async def paused_at(self, run_id: uuid.UUID) -> str | None:
        return await self.runner.paused_node(run_id)

    def step_started(self, run_id: uuid.UUID, node: str) -> dt.datetime:
        """When `node` last started in the run's current round (a re-run overwrites the row)."""
        return self.scalar(  # type: ignore[no-any-return]
            "SELECT s.started_at FROM run_steps s JOIN runs r ON r.id = s.run_id "
            "AND s.input_set_id = r.current_input_set_id WHERE s.run_id = :r AND s.node = :n",
            r=run_id, n=node,
        )  # fmt: skip

    def calc(
        self, run_id: uuid.UUID, formula_id: str, item_key: str | None = None
    ) -> dict[str, Any]:
        """`results` of one calc record of the current round (the numbers calc produced)."""
        rows = self.rows(
            "SELECT c.result, c.intermediates FROM calc_records c JOIN findings f ON f.id = "
            "c.finding_id JOIN runs r ON r.id = f.run_id AND f.input_set_id = "
            "r.current_input_set_id WHERE f.run_id = :r AND c.formula_id = :f "
            "AND (CAST(:k AS text) IS NULL OR f.item_key = :k)",
            r=run_id, f=formula_id, k=item_key,
        )  # fmt: skip
        assert len(rows) == 1, f"{len(rows)} calc records for {formula_id}"
        return {**rows[0][0]["results"], "intermediates": rows[0][1]["intermediates"]}

    def findings(self, run_id: uuid.UUID) -> dict[str, dict[str, Any]]:
        """The current round's findings by item key, as the API serves them."""
        body = self.call("GET", f"/runs/{run_id}/findings")
        return {f["item_key"]: f for f in body["items"]}


async def _no_ingest(job: ClaimedJob) -> None:
    """The worker has no `document.ingest` handler yet (HANDOFF). `index_clauses` indexes the
    same version inside the run, so the queued ingest job is accepted and does nothing."""


Check = Callable[[], bool]
