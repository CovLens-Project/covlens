"""Queue handlers for `run.start` and `run.resume` (02 §3).

Payloads: `run.start` is `{"run_id": "<uuid>"}`, plus `"retry": true` to continue a failed run
from its last checkpoint (D-48); `run.resume` is a `ResumePayload` plus
`run_id` (`{"run_id", "route", "decision_ids", "reviewer_id"}`). The job's own `run_id`
column wins over the payload when both are present.
"""

import uuid
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from covlens.domain.types import JobKind
from covlens.graph.runner import GraphRunner
from covlens.graph.state import ResumePayload


class JobLike(Protocol):
    # Properties, so the frozen `ClaimedJob` model satisfies this without graph
    # importing from worker (layer direction, backend/CLAUDE.md).
    @property
    def run_id(self) -> uuid.UUID | None: ...
    @property
    def payload(self) -> Any: ...


JobHandler = Callable[[Any], Awaitable[None]]


def _run_id(job: JobLike) -> uuid.UUID:
    raw = job.run_id or (job.payload or {}).get("run_id")
    if raw is None:
        raise ValueError("job has no run_id")
    return raw if isinstance(raw, uuid.UUID) else uuid.UUID(str(raw))


def make_run_handlers(runner: GraphRunner) -> dict[JobKind, JobHandler]:
    async def start(job: JobLike) -> None:
        if (job.payload or {}).get("retry"):
            await runner.retry_run(_run_id(job))
        else:
            await runner.start_run(_run_id(job))

    async def resume(job: JobLike) -> None:
        body = {k: v for k, v in job.payload.items() if k != "run_id"}
        await runner.resume_run(_run_id(job), ResumePayload.model_validate(body))

    return {JobKind.RUN_START: start, JobKind.RUN_RESUME: resume}
