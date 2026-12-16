"""D-02: intake fixes the input set (03 §4.1): versions, exclusions, conflicts, missing."""

import datetime as dt
import hashlib
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.graph.intake_plan import plan_intake
from covlens.graph.nodes.intake import record_input_set
from covlens.graph.state import ResumePayload
from graph.conftest import RunnerFactory

Sessions = async_sessionmaker[AsyncSession]
REF = dt.date(2025, 12, 31)

AddVersion = Callable[..., uuid.UUID]


class Project:
    """A project of its own (the shared one in conftest collects other tests' documents)."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        tag = uuid.uuid4().hex[:8]
        with engine.begin() as conn:
            self.user = conn.execute(
                text(
                    "INSERT INTO users (email, password_hash, role, display_name) "
                    "VALUES (:e, 'h', 'operator', 'u') RETURNING id"
                ),
                {"e": f"{tag}@x.test"},
            ).scalar_one()
            self.id = conn.execute(
                text(
                    "INSERT INTO projects (code, name, language, config_key) "
                    "VALUES (:c, 'MOCK_intake', 'en', 'vl') RETURNING id"
                ),
                {"c": f"I{tag}"},
            ).scalar_one()

    def document(self, role: str) -> uuid.UUID:
        with self.engine.begin() as conn:
            return conn.execute(  # type: ignore[no-any-return]
                text(
                    "INSERT INTO documents (project_id, role, title) "
                    "VALUES (:p, :r, 'MOCK_doc') RETURNING id"
                ),
                {"p": self.id, "r": role},
            ).scalar_one()

    def version(
        self,
        document: uuid.UUID,
        label: str,
        valid_from: dt.date | None,
        valid_to: dt.date | None,
        *,
        is_mock: bool = False,
    ) -> uuid.UUID:
        sha = hashlib.sha256(f"{document}{label}".encode()).hexdigest()
        with self.engine.begin() as conn:
            return conn.execute(  # type: ignore[no-any-return]
                text(
                    "INSERT INTO document_versions (document_id, version_label, valid_from, "
                    "valid_to, language, is_mock, s3_key, sha256, size, mime) VALUES "
                    "(:d, :l, :f, :t, 'en', :m, :k, :s, 1, 'application/pdf') RETURNING id"
                ),
                {
                    "d": document, "l": label, "f": valid_from, "t": valid_to, "m": is_mock,
                    "k": f"MOCK/{label}.pdf", "s": sha,
                },
            ).scalar_one()  # fmt: skip

    def run(self) -> uuid.UUID:
        start = dt.date(2000, 1, 1) + dt.timedelta(days=uuid.uuid4().int % 100_000)
        with self.engine.begin() as conn:
            return conn.execute(  # type: ignore[no-any-return]
                text(
                    "INSERT INTO runs (project_id, run_no, period_start, period_end, tz, "
                    "reference_date, status, missing, requested_by) VALUES "
                    "(:p, :n, :s, :e, 'UTC', :r, 'queued', '{}', :u) RETURNING id"
                ),
                {
                    "p": self.id, "n": f"R-{uuid.uuid4().hex[:8]}", "s": start,
                    "e": start + dt.timedelta(days=89), "r": REF, "u": self.user,
                },
            ).scalar_one()  # fmt: skip


@pytest.fixture
def project(migrated_engine: Engine) -> Project:
    return Project(migrated_engine)


@pytest.fixture
def full_set(project: Project) -> dict[str, uuid.UUID]:
    """license (two issues, VL-03 and VL-10 style), model, actuals: nothing missing."""
    lic = project.document("license")
    ids = {
        "old": project.version(lic, "old", dt.date(2024, 2, 7), dt.date(2025, 9, 5)),
        "new": project.version(lic, "new", dt.date(2025, 9, 5), None),
        "model": project.version(project.document("model"), "model", None, None),
        "actuals": project.version(project.document("actuals"), "actuals", None, None),
    }
    return ids


async def rows(sessions: Sessions, sql: str, run_id: uuid.UUID) -> list[Any]:
    async with sessions() as s:
        return list((await s.execute(text(sql), {"r": run_id})).all())


async def plan(sessions: Sessions, project: Project, items: list[str] | None = None) -> Any:
    async with sessions() as s:
        return await plan_intake(s, project.id, REF, items)


async def test_plan_selects_in_force_version_and_excludes_replaced(
    sessions: Sessions, project: Project, full_set: dict[str, uuid.UUID]
) -> None:
    result = await plan(sessions, project)
    assert {i.document_version_id for i in result.inputs} == {
        full_set["new"], full_set["model"], full_set["actuals"]
    }  # fmt: skip
    assert [(e.document_version_id, e.reason) for e in result.exclusions] == [
        (full_set["old"], "superseded")
    ]
    assert result.missing == {"availability": []}
    assert result.conflicts == []


async def test_plan_reports_missing_roles_sorted(sessions: Sessions, project: Project) -> None:
    project.version(project.document("license"), "lic", dt.date(2025, 1, 1), None)
    result = await plan(sessions, project)
    assert result.missing == {"availability": ["actuals", "model"]}
    assert result.missing_roles == ["actuals", "model"]


async def test_plan_unknown_check_item_is_an_error(sessions: Sessions, project: Project) -> None:
    with pytest.raises(ValueError, match="unknown check items"):
        await plan(sessions, project, ["nope"])


async def test_plan_conflict_is_not_counted_as_missing_and_not_picked(
    sessions: Sessions, project: Project
) -> None:
    lic = project.document("license")
    a = project.version(lic, "a", dt.date(2025, 1, 1), None)
    b = project.version(lic, "b", dt.date(2025, 6, 1), None)
    result = await plan(sessions, project)
    assert [(c.document_id, c.role, set(c.version_ids)) for c in result.conflicts] == [
        (lic, "license", {a, b})
    ]
    assert result.inputs == []
    assert result.missing == {"availability": ["actuals", "model"]}  # license is not listed


async def test_plan_mock_version_is_selected_like_any_other(
    sessions: Sessions, project: Project
) -> None:
    real = project.document("license")
    project.version(real, "MOCK_v1", dt.date(2025, 1, 1), None, is_mock=True)
    result = await plan(sessions, project)
    assert "license" not in result.missing["availability"]
    assert [i.role for i in result.inputs] == ["license"]


async def test_plan_query_count_is_fixed(
    sessions: Sessions, project: Project, full_set: dict[str, uuid.UUID]
) -> None:
    from sqlalchemy import event

    statements: list[str] = []
    async with sessions() as s:
        sync = s.bind.sync_engine  # type: ignore[union-attr]
        listener = lambda conn, cur, stmt, *a: statements.append(stmt)  # noqa: E731
        event.listen(sync, "before_cursor_execute", listener)
        try:
            await plan_intake(s, project.id, REF)
        finally:
            event.remove(sync, "before_cursor_execute", listener)
    assert len(statements) == 2


async def test_node_writes_inputs_exclusions_and_missing(
    new_runner: RunnerFactory,
    sessions: Sessions,
    project: Project,
    full_set: dict[str, uuid.UUID],
) -> None:
    run_id = project.run()
    async with new_runner() as runner:
        await runner.start_run(run_id)
        state = await runner.state_values(run_id)
    inputs = await rows(
        sessions,
        "SELECT role, document_version_id, sha256, s3_key, input_set_id, previous_input_set_id "
        "FROM run_inputs WHERE run_id = :r",
        run_id,
    )
    assert {r[1] for r in inputs} == {full_set["new"], full_set["model"], full_set["actuals"]}
    assert {r[0] for r in inputs} == {"license", "model", "actuals"}
    assert all(len(r[2]) == 64 and r[3].startswith("MOCK/") for r in inputs)
    assert {str(r[4]) for r in inputs} == {state["input_set_id"]}
    assert {r[5] for r in inputs} == {None}
    excl = await rows(
        sessions, "SELECT document_version_id, reason FROM run_input_exclusions WHERE run_id = :r",
        run_id,
    )  # fmt: skip
    assert excl == [(full_set["old"], "superseded")]
    assert state["missing"] == []
    assert state["warnings"] == []
    assert await rows(sessions, "SELECT missing FROM runs WHERE id = :r", run_id) == [([],)]


async def test_node_reports_missing_and_version_conflict(
    new_runner: RunnerFactory, sessions: Sessions, project: Project
) -> None:
    lic = project.document("license")
    a = project.version(lic, "a", dt.date(2025, 1, 1), None)
    b = project.version(lic, "b", dt.date(2025, 6, 1), None)
    run_id = project.run()
    async with new_runner() as runner:
        await runner.start_run(run_id)
        state = await runner.state_values(run_id)
    assert state["missing"] == ["actuals", "model"]
    (warning,) = state["warnings"]
    assert warning["code"] == "version_conflict"
    assert warning["document_id"] == str(lic)
    assert set(warning["version_ids"]) == {str(a), str(b)}
    assert await rows(sessions, "SELECT missing FROM runs WHERE id = :r", run_id) == [
        (["actuals", "model"],)
    ]
    assert await rows(sessions, "SELECT 1 FROM run_inputs WHERE run_id = :r", run_id) == []


async def test_recording_the_same_input_set_twice_leaves_no_duplicates(
    sessions: Sessions, project: Project, full_set: dict[str, uuid.UUID]
) -> None:
    run_id = project.run()
    input_set = uuid.uuid4()
    for _ in range(2):
        async with sessions() as s, s.begin():
            await record_input_set(
                s,
                run_id=run_id,
                input_set_id=input_set,
                previous_input_set_id=None,
                plan=await plan_intake(s, project.id, REF),
            )
    assert len(await rows(sessions, "SELECT 1 FROM run_inputs WHERE run_id = :r", run_id)) == 3
    assert (
        len(await rows(sessions, "SELECT 1 FROM run_input_exclusions WHERE run_id = :r", run_id))
        == 1
    )


async def test_supplement_reentry_links_previous_input_set_and_reads_new_material(
    new_runner: RunnerFactory, sessions: Sessions, project: Project
) -> None:
    project.version(project.document("license"), "lic", dt.date(2025, 1, 1), None)
    run_id = project.run()
    async with new_runner() as runner:
        await runner.start_run(run_id)
        first = (await runner.state_values(run_id))["input_set_id"]
        assert (await runner.state_values(run_id))["missing"] == ["actuals", "model"]

        project.version(project.document("model"), "model", None, None)
        project.version(project.document("actuals"), "actuals", None, None)
        await runner.mark_waiting_supplement(run_id)
        await runner.resume_run(
            run_id,
            ResumePayload(
                route="supplement", decision_ids=[uuid.uuid4()], reviewer_id=uuid.uuid4()
            ),
        )
        state = await runner.state_values(run_id)
    second = state["input_set_id"]
    assert first != second and state["missing"] == []
    links = await rows(
        sessions,
        "SELECT input_set_id, previous_input_set_id, count(*) FROM run_inputs "
        "WHERE run_id = :r GROUP BY 1, 2",
        run_id,
    )
    assert {(str(a), str(b) if b else None, n) for a, b, n in links} == {
        (first, None, 1),
        (second, first, 3),
    }
