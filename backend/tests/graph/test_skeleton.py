"""D-01: graph skeleton with empty nodes (03 §2, §7 "그래프")."""

import uuid
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.graph.nodes import NODES, STAGES, NodeFn
from covlens.graph.runner import InvalidResume
from covlens.graph.state import ResumePayload, RunState
from graph.conftest import RunnerFactory

Sessions = async_sessionmaker[AsyncSession]


def no_review(state: RunState) -> bool:
    return False


def payload(route: str) -> ResumePayload:
    return ResumePayload(
        route=route,  # type: ignore[arg-type]
        decision_ids=[uuid.uuid4()],
        reviewer_id=uuid.uuid4(),
    )


async def steps(sessions: Sessions, run_id: uuid.UUID) -> list[tuple[str, int, str]]:
    async with sessions() as s:
        rows = await s.execute(
            text("SELECT node, stage, status FROM run_steps WHERE run_id = :r ORDER BY started_at"),
            {"r": run_id},
        )
        return [(r[0], r[1], r[2]) for r in rows]


async def run_row(sessions: Sessions, run_id: uuid.UUID) -> tuple[str, str | None]:
    async with sessions() as s:
        row = (
            await s.execute(
                text("SELECT status, current_node FROM runs WHERE id = :r"), {"r": run_id}
            )
        ).one()
        return row[0], row[1]


def counting(name: str, calls: list[str], extra: dict[str, Any] | None = None) -> NodeFn:
    original = NODES[name]

    async def node(state: RunState) -> dict[str, Any]:
        calls.append(name)
        return {**await original(state), **(extra or {})}

    return node


async def test_empty_graph_runs_end_to_end_and_records_steps(
    new_runner: RunnerFactory, sessions: Sessions, run_id: uuid.UUID
) -> None:
    async with new_runner(needs_review=no_review) as runner:
        await runner.start_run(run_id)

    assert await run_row(sessions, run_id) == ("published", "publish")
    got = await steps(sessions, run_id)
    names = [n for n, _, _ in got]
    assert names[0] == "intake"
    assert set(names[1:4]) == {"index_clauses", "map_model", "prep_actuals"}
    assert names[4:] == [
        "resolve_rules",
        "compare",
        "review_gate",
        "draft",
        "publish_gate",
        "publish",
    ]
    assert all(status == "done" for _, _, status in got)
    assert {n: stage for n, stage, _ in got} == {n: STAGES[n] for n in names}
    assert STAGES["compare"] == 2 and STAGES["intake"] == 1 and STAGES["publish"] == 3


async def test_resolve_rules_waits_for_all_three_branches_once(
    new_runner: RunnerFactory, run_id: uuid.UUID
) -> None:
    seen: list[set[str]] = []

    async def slow_model(state: RunState) -> dict[str, Any]:
        import asyncio

        await asyncio.sleep(0.3)
        return await NODES["map_model"](state)

    async def resolve(state: RunState) -> dict[str, Any]:
        seen.append(set(state["prep"]))
        return {}

    async with new_runner(
        needs_review=no_review, node_overrides={"map_model": slow_model, "resolve_rules": resolve}
    ) as runner:
        await runner.start_run(run_id)

    assert seen == [{"clauses", "model", "actuals"}]


async def test_stops_at_human_review(
    new_runner: RunnerFactory, sessions: Sessions, run_id: uuid.UUID
) -> None:
    async with new_runner() as runner:
        await runner.start_run(run_id)
        assert await runner.paused_node(run_id) == "human_review"

    assert await run_row(sessions, run_id) == ("waiting_review", "human_review")
    assert ("human_review", 3, "waiting") in await steps(sessions, run_id)


async def test_approve_goes_to_draft_then_stops_at_publish_gate_then_publishes(
    new_runner: RunnerFactory, sessions: Sessions, run_id: uuid.UUID
) -> None:
    async with new_runner() as runner:
        await runner.start_run(run_id)
        await runner.resume_run(run_id, payload("approve"))
        assert await runner.paused_node(run_id) == "publish_gate"
        assert await run_row(sessions, run_id) == ("waiting_publish", "publish_gate")
        assert (await runner.state_values(run_id))["draft_id"]

        await runner.resume_run(run_id, payload("publish"))

    assert await run_row(sessions, run_id) == ("published", "publish")
    final = {n: s for n, _, s in await steps(sessions, run_id)}
    assert final["draft"] == "done" and final["publish_gate"] == "done"
    assert final["human_review"] == "done" and final["publish"] == "done"


async def test_revise_rules_restarts_from_resolve_rules(
    new_runner: RunnerFactory, sessions: Sessions, run_id: uuid.UUID
) -> None:
    calls: list[str] = []
    overrides = {
        n: counting(n, calls) for n in ("intake", "index_clauses", "resolve_rules", "compare")
    }
    async with new_runner(node_overrides=overrides) as runner:
        await runner.start_run(run_id)
        await runner.resume_run(run_id, payload("revise_rules"))
        assert await runner.paused_node(run_id) == "human_review"

    assert calls.count("resolve_rules") == 2 and calls.count("compare") == 2
    assert calls.count("intake") == 1 and calls.count("index_clauses") == 1
    assert await run_row(sessions, run_id) == ("waiting_review", "human_review")


async def test_supplement_restarts_from_intake_with_new_input_set(
    new_runner: RunnerFactory, sessions: Sessions, run_id: uuid.UUID
) -> None:
    calls: list[str] = []
    async with new_runner(node_overrides={"intake": counting("intake", calls)}) as runner:
        await runner.start_run(run_id)
        first = (await runner.state_values(run_id))["input_set_id"]
        await runner.mark_waiting_supplement(run_id)
        assert await run_row(sessions, run_id) == ("waiting_supplement", "human_review")

        await runner.resume_run(run_id, payload("supplement"))
        second = (await runner.state_values(run_id))["input_set_id"]

    assert calls == ["intake", "intake"]
    assert first != second
    assert await run_row(sessions, run_id) == ("waiting_review", "human_review")
    async with sessions() as s:
        count = (
            await s.execute(
                text("SELECT count(*) FROM run_steps WHERE run_id = :r AND node = 'intake'"),
                {"r": run_id},
            )
        ).scalar_one()
    assert count == 2  # one row per input set (03 §2.3)


async def test_reject_run_ends_without_publishing(
    new_runner: RunnerFactory, sessions: Sessions, run_id: uuid.UUID
) -> None:
    async with new_runner() as runner:
        await runner.start_run(run_id)
        await runner.resume_run(run_id, payload("reject_run"))
        assert await runner.paused_node(run_id) is None

    assert await run_row(sessions, run_id) == ("rejected", "human_review")
    names = [n for n, _, _ in await steps(sessions, run_id)]
    assert "draft" not in names and "publish" not in names


def test_invalid_route_is_a_validation_error() -> None:
    with pytest.raises(ValidationError):
        ResumePayload.model_validate(
            {"route": "delete_everything", "decision_ids": [], "reviewer_id": str(uuid.uuid4())}
        )


async def test_resume_with_route_for_the_other_stop_is_refused_and_run_stays_paused(
    new_runner: RunnerFactory, sessions: Sessions, run_id: uuid.UUID
) -> None:
    async with new_runner() as runner:
        await runner.start_run(run_id)
        with pytest.raises(InvalidResume):
            await runner.resume_run(run_id, payload("publish"))
        assert await run_row(sessions, run_id) == ("waiting_review", "human_review")
        await runner.resume_run(run_id, payload("approve"))  # still resumable
        with pytest.raises(InvalidResume):
            await runner.resume_run(run_id, payload("approve"))  # publish_gate wants publish
        assert await runner.paused_node(run_id) == "publish_gate"


async def test_failing_branch_is_recorded_and_the_rest_continue(
    new_runner: RunnerFactory, sessions: Sessions, run_id: uuid.UUID
) -> None:
    attempts: list[int] = []
    seen: list[dict[str, Any]] = []

    async def broken(state: RunState) -> dict[str, Any]:
        attempts.append(1)
        raise ConnectionError("model parser down")

    async def resolve(state: RunState) -> dict[str, Any]:
        seen.append(dict(state["prep"]))
        return {}

    async with new_runner(node_overrides={"map_model": broken, "resolve_rules": resolve}) as runner:
        await runner.start_run(run_id)
        values = await runner.state_values(run_id)

    assert len(attempts) == 3  # RetryPolicy(max_attempts=3)
    assert seen[0]["model"]["status"] == "failed"
    assert "ConnectionError" in (seen[0]["model"]["reason"] or "")
    assert seen[0]["clauses"]["status"] == "ok" and seen[0]["actuals"]["status"] == "ok"
    assert [w["source"] for w in values["warnings"]] == ["map_model"]
    assert await run_row(sessions, run_id) == ("waiting_review", "human_review")
    final = {n: s for n, _, s in await steps(sessions, run_id)}
    assert final["map_model"] == "failed" and final["compare"] == "done"


async def test_prep_branch_raising_value_error_is_retried_then_marked_failed(
    new_runner: RunnerFactory, sessions: Sessions, run_id: uuid.UUID
) -> None:
    attempts: list[int] = []
    seen: list[dict[str, Any]] = []

    async def broken(state: RunState) -> dict[str, Any]:
        attempts.append(1)
        raise ValueError("bad sheet layout")

    async def resolve(state: RunState) -> dict[str, Any]:
        seen.append(dict(state["prep"]))
        return {}

    async with new_runner(node_overrides={"map_model": broken, "resolve_rules": resolve}) as runner:
        await runner.start_run(run_id)

    assert len(attempts) == 3
    assert seen[0]["model"]["status"] == "failed"
    assert "ValueError" in (seen[0]["model"]["reason"] or "")
    assert seen[0]["clauses"]["status"] == "ok" and seen[0]["actuals"]["status"] == "ok"
    assert await run_row(sessions, run_id) == ("waiting_review", "human_review")


def test_failure_reason_masks_database_password(monkeypatch: pytest.MonkeyPatch) -> None:
    from covlens.graph.build import _failure_reason
    from covlens.settings import get_settings

    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:Zq9-hunter-pw@db:5432/x")
    get_settings.cache_clear()
    try:
        reason = _failure_reason(RuntimeError("connect failed, password Zq9-hunter-pw rejected"))
    finally:
        get_settings.cache_clear()
    assert "Zq9-hunter-pw" not in reason
    assert "RuntimeError" in reason


async def test_failure_outside_prep_branches_fails_the_run(
    new_runner: RunnerFactory, sessions: Sessions, run_id: uuid.UUID
) -> None:
    async def broken(state: RunState) -> dict[str, Any]:
        raise RuntimeError("boom")

    async with new_runner(node_overrides={"compare": broken}) as runner:
        with pytest.raises(RuntimeError):
            await runner.start_run(run_id)

    assert (await run_row(sessions, run_id))[0] == "failed"


async def test_resume_works_after_worker_restart(
    new_runner: RunnerFactory, sessions: Sessions, run_id: uuid.UUID
) -> None:
    async with new_runner() as before:
        await before.start_run(run_id)

    async with new_runner() as after_first_restart:  # new engine, saver and graph objects
        await after_first_restart.resume_run(run_id, payload("approve"))

    async with new_runner() as after_second_restart:
        assert await after_second_restart.paused_node(run_id) == "publish_gate"
        await after_second_restart.resume_run(run_id, payload("publish"))

    assert (await run_row(sessions, run_id))[0] == "published"


async def test_warnings_from_parallel_branches_are_concatenated(
    new_runner: RunnerFactory, run_id: uuid.UUID
) -> None:
    def warn(name: str) -> NodeFn:
        original = NODES[name]

        async def node(state: RunState) -> dict[str, Any]:
            return {**await original(state), "warnings": [{"source": name}]}

        return node

    overrides = {n: warn(n) for n in ("index_clauses", "map_model", "prep_actuals")}
    async with new_runner(needs_review=no_review, node_overrides=overrides) as runner:
        await runner.start_run(run_id)
        values = await runner.state_values(run_id)

    assert sorted(w["source"] for w in values["warnings"]) == [
        "index_clauses",
        "map_model",
        "prep_actuals",
    ]
    # `resolve_rules` adds its own work/reuse summary under "rules" (D-04).
    assert set(values["prep"]) == {"clauses", "model", "actuals", "rules"}


async def test_needs_explain_routes_through_explain(
    new_runner: RunnerFactory, sessions: Sessions, run_id: uuid.UUID
) -> None:
    async def compare(state: RunState) -> dict[str, Any]:
        return {"needs_explain": True}

    async with new_runner(needs_review=no_review, node_overrides={"compare": compare}) as runner:
        await runner.start_run(run_id)

    names = [n for n, _, _ in await steps(sessions, run_id)]
    assert names.index("explain") == names.index("compare") + 1
