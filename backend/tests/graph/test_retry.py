"""F-06: a failed run continues from its last checkpoint (D-48)."""

import uuid
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.domain.types import JobKind
from covlens.graph.handlers import make_run_handlers
from covlens.graph.nodes import NODES
from covlens.graph.runner import InvalidResume
from covlens.graph.state import RunState
from covlens.worker.queue import ClaimedJob
from graph.conftest import RunnerFactory
from graph.test_skeleton import counting, payload, run_row

Sessions = async_sessionmaker[AsyncSession]


def flaky_compare(calls: list[str], broken: list[bool]) -> Any:
    async def node(state: RunState) -> dict[str, Any]:
        calls.append("compare")
        if broken:
            raise RuntimeError("database went away")
        return await NODES["compare"](state)

    return node


async def test_retry_continues_after_the_failed_node_without_redoing_earlier_ones(
    new_runner: RunnerFactory, sessions: Sessions, run_id: uuid.UUID
) -> None:
    calls: list[str] = []
    broken = [True]
    overrides = {
        "intake": counting("intake", calls),
        "resolve_rules": counting("resolve_rules", calls),
        "compare": flaky_compare(calls, broken),
    }
    async with new_runner(node_overrides=overrides) as runner:
        with pytest.raises(RuntimeError):
            await runner.start_run(run_id)
        assert (await run_row(sessions, run_id))[0] == "failed"

        broken.clear()
        job = ClaimedJob(
            id=uuid.uuid4(),
            kind=JobKind.RUN_START.value,
            run_id=run_id,
            payload={"run_id": str(run_id), "retry": True},
            attempts=1,
        )
        await make_run_handlers(runner)[JobKind.RUN_START](job)

    assert calls.count("intake") == 1 and calls.count("resolve_rules") == 1
    assert calls.count("compare") >= 2
    assert (await run_row(sessions, run_id))[0] == "waiting_review"


async def test_retry_of_a_run_without_checkpoint_starts_it(
    new_runner: RunnerFactory, sessions: Sessions, run_id: uuid.UUID
) -> None:
    async with new_runner() as runner:
        await runner.retry_run(run_id)

    assert (await run_row(sessions, run_id))[0] == "waiting_review"


async def test_retrying_a_resume_job_after_a_later_node_failed_continues_the_run(
    new_runner: RunnerFactory, sessions: Sessions, run_id: uuid.UUID
) -> None:
    calls: list[str] = []
    broken: list[bool] = []
    overrides = {
        "resolve_rules": counting("resolve_rules", calls),
        "compare": flaky_compare(calls, broken),
    }
    job = ClaimedJob(
        id=uuid.uuid4(),
        kind=JobKind.RUN_RESUME.value,
        run_id=run_id,
        payload={
            "run_id": str(run_id),
            "route": "revise_rules",
            "decision_ids": [],
            "reviewer_id": str(uuid.uuid4()),
        },
        attempts=1,
    )
    async with new_runner(node_overrides=overrides) as runner:
        await runner.start_run(run_id)
        assert await runner.paused_node(run_id) == "human_review"

        broken.append(True)
        resume = make_run_handlers(runner)[JobKind.RUN_RESUME]
        with pytest.raises(RuntimeError):
            await resume(job)
        assert (await run_row(sessions, run_id))[0] == "failed"
        assert await runner.paused_node(run_id) == "compare"

        broken.clear()
        await resume(job)  # the queue hands the same job back

    assert calls.count("resolve_rules") == 2
    assert (await run_row(sessions, run_id))[0] == "waiting_review"


async def test_a_resume_for_another_interrupt_is_still_refused(
    new_runner: RunnerFactory, run_id: uuid.UUID
) -> None:
    async with new_runner() as runner:
        await runner.start_run(run_id)
        with pytest.raises(InvalidResume):
            await runner.resume_run(run_id, payload("publish"))
