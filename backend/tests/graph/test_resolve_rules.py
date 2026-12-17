"""D-04 part 2: `resolve_rules` branch by branch (03 §4.5) with a scripted fake LLM.

Clause texts are invented MOCK text inserted directly; search is the real hybrid search over
the hash fake embedder, except where a test patches it to be empty.
"""

import datetime as dt
import json
import uuid
from contextlib import contextmanager
from typing import Any

import pytest
from langchain_core.runnables.config import var_child_runnable_config
from sqlalchemy import Engine, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import sessionmaker

from covlens.db.models import (
    Approval,
    AuditEvent,
    Clause,
    CoverageReport,
    LlmCall,
    MissingTypeApproval,
    ReviewDecision,
    ReviewRequest,
    RuleVersion,
)
from covlens.domain.config import load_project
from covlens.graph import rule_bundle
from covlens.graph.deps import DEPS_KEY, SESSION_FACTORY_KEY, NodeDeps
from covlens.graph.nodes import resolve_rules
from covlens.graph.review_apply import apply_decisions
from covlens.graph.review_store import pending_missing_types, unapproved_rules
from covlens.graph.state import RunState
from covlens.ingest.clauses import clause_evidence_id, hash_clause_text
from covlens.llm.calllog import InMemoryCallLog, SqlCallLog
from covlens.llm.errors import LlmFailed
from covlens.llm.fake import FakeBackend, FakeReply
from covlens.llm.schemas import Interpretation, InterpretationSet, RuleDraft, Threshold
from covlens.search.chunks import ClauseText, store_clause_chunks
from covlens.search.embedder import FakeEmbedder
from covlens.tools import rules_memory

Sessions = async_sessionmaker[AsyncSession]
TARGET = "The Interconnector availability target is at least 93.4% in each year."
OTHER = "Annual availability target shall be 95% of hours."
QUOTE = "availability target is at least 93.4%"
SLOT = "availability_target"
SLOT_TYPE = "interconnector_availability"
ALWAYS = {
    "termination_event",
    "event_of_default",
    "reporting_obligation",
    "change_in_law",
    "cure_period",
}


class World:
    def __init__(self, engine: Engine, docs: list[list[tuple[str, str, str | None]]]) -> None:
        """`docs`: per document a list of (clause_no, text, label)."""
        self.engine = engine
        tag = uuid.uuid4().hex[:8]
        self.input_set = uuid.uuid4()
        self.versions: list[uuid.UUID] = []
        self.evidence: dict[str, str] = {}
        with engine.begin() as conn:
            self.user = conn.execute(
                text(
                    "INSERT INTO users (email, password_hash, role, display_name) "
                    "VALUES (:e, 'h', 'reviewer', 'u') RETURNING id"
                ),
                {"e": f"{tag}@x.test"},
            ).scalar_one()
            self.project = conn.execute(
                text(
                    "INSERT INTO projects (code, name, language, config_key) "
                    "VALUES (:c, 'MOCK_p', 'en', 'vl') RETURNING id"
                ),
                {"c": f"RR{tag}"},
            ).scalar_one()
            self.run_id = self._new_run(conn, "R-" + tag)
            for n, clauses in enumerate(docs):
                doc = conn.execute(
                    text(
                        "INSERT INTO documents (project_id, role, title) "
                        "VALUES (:p, 'license', :t) RETURNING id"
                    ),
                    {"p": self.project, "t": f"MOCK_doc{n}"},
                ).scalar_one()
                version = conn.execute(
                    text(
                        "INSERT INTO document_versions (document_id, version_label, language, "
                        "is_mock, s3_key, sha256, size, mime) VALUES "
                        "(:d, 'v1', 'en', true, 'k', :h, 1, 'application/pdf') RETURNING id"
                    ),
                    {"d": doc, "h": uuid.uuid4().hex},
                ).scalar_one()
                self.versions.append(version)
                conn.execute(
                    text(
                        "INSERT INTO run_inputs (run_id, input_set_id, role, document_version_id, "
                        "sha256, s3_key) VALUES (:r, :i, 'license', :v, 'h', 'k')"
                    ),
                    {"r": self.run_id, "i": self.input_set, "v": version},
                )
                for no, body, label in clauses:
                    clause = conn.execute(
                        text(
                            "INSERT INTO clauses (document_version_id, clause_no, text, text_hash, "
                            "language, needs_source_check) VALUES (:v, :n, :t, :h, 'en', false) "
                            "RETURNING id"
                        ),
                        {"v": version, "n": no, "t": body, "h": hash_clause_text(body)},
                    ).scalar_one()
                    self.evidence[no] = clause_evidence_id(version, no)
                    if label:
                        conn.execute(
                            text(
                                "INSERT INTO clause_labels (clause_id, label, confidence, source) "
                                "VALUES (:c, :l, 0.9, 'llm')"
                            ),
                            {"c": clause, "l": label},
                        )

    def _new_run(self, conn: Any, run_no: str) -> uuid.UUID:
        start = dt.date(2000, 1, 1) + dt.timedelta(days=uuid.uuid4().int % 100_000)
        return conn.execute(  # type: ignore[no-any-return]
            text(
                "INSERT INTO runs (project_id, run_no, period_start, period_end, tz, "
                "reference_date, status, missing, requested_by) VALUES "
                "(:p, :n, :s, :e, 'UTC', '2025-12-31', 'queued', '{}', :u) RETURNING id"
            ),
            {"p": self.project, "n": run_no, "s": start, "e": start + dt.timedelta(days=89),
             "u": self.user},
        ).scalar_one()  # fmt: skip

    def other_run(self) -> uuid.UUID:
        with self.engine.begin() as conn:
            return self._new_run(conn, "R-" + uuid.uuid4().hex[:8])

    async def index(self, sessions: Sessions) -> None:
        async with sessions() as s, s.begin():
            rows = (
                await s.scalars(select(Clause).where(Clause.document_version_id.in_(self.versions)))
            ).all()
            await store_clause_chunks(
                s, FakeEmbedder(), [ClauseText(clause_id=c.id, text=c.text) for c in rows]
            )

    def state(self, *, clauses_failed: bool = False) -> RunState:
        prep: dict[str, Any] = {}
        if clauses_failed:
            prep["clauses"] = {"status": "failed", "reason": "x", "work": 0, "reuse": 0}
        return {  # type: ignore[typeddict-item]
            "run_id": str(self.run_id),
            "project_id": str(self.project),
            "input_set_id": str(self.input_set),
            "reference_date": "2025-12-31",
            "prep": prep,
        }


def draft(world: World, clause_no: str = "SC4", **over: Any) -> RuleDraft:
    fields: dict[str, Any] = {
        "slot_key": SLOT,
        "metric": "availability_pct",
        "comparator": ">=",
        "threshold": Threshold(value="93.4", unit="%"),
        "formula_id": "vl.availability",
        "input_refs": ["availability_pct"],
        "quote": QUOTE,
        "evidence_ids": [world.evidence[clause_no]],
    }
    fields.update(over)
    return RuleDraft(**fields)


def bad_quote(world: World) -> RuleDraft:
    return draft(world, quote="availability is guaranteed at 93.4% always")


def ambiguous(world: World) -> RuleDraft:
    return draft(world, ambiguous=True, ambiguity_note="정전 포함 여부가 두 가지로 읽힌다.")


def queue(backend: FakeBackend, task: str, *drafts: RuleDraft) -> None:
    backend.queue(task, *(FakeReply(output=d) for d in drafts))


def tasks(backend: FakeBackend) -> list[str]:
    return [r.spec.name for r in backend.requests]


@pytest.fixture(autouse=True)
def one_slot_config(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests follow one slot through the node. The VL config has two slots on the same
    clause (D-43 (2)), so keep `availability_target` only; the VL slot pair has its own tests
    in `test_vl_rule_set.py`."""
    config = load_project("vl")
    one = config.model_copy(update={"slots": [s for s in config.slots if s.slot_key == SLOT]})
    monkeypatch.setattr(resolve_rules, "load_project", lambda _key: one)


@pytest.fixture
def backend() -> FakeBackend:
    return FakeBackend()


@pytest.fixture
def log() -> InMemoryCallLog:
    return InMemoryCallLog()


@pytest.fixture
def deps(backend: FakeBackend, log: InMemoryCallLog) -> NodeDeps:
    return NodeDeps(embedder=FakeEmbedder(), call_log=log, llm_backend=backend)


@pytest.fixture
async def world(migrated_engine: Engine, sessions: Sessions) -> World:
    w = World(
        migrated_engine, [[("SC4", TARGET, SLOT_TYPE), ("SC5", "Notices are written.", None)]]
    )
    await w.index(sessions)
    return w


async def call_node(state: RunState, sessions: Sessions, deps: NodeDeps) -> dict[str, Any]:
    token = var_child_runnable_config.set(
        {"configurable": {SESSION_FACTORY_KEY: sessions, DEPS_KEY: deps}}
    )
    try:
        return await resolve_rules.run(state)
    finally:
        var_child_runnable_config.reset(token)


async def rules_of(sessions: Sessions, run_id: uuid.UUID) -> dict[str, RuleVersion]:
    async with sessions() as s:
        rows = await s.scalars(select(RuleVersion).where(RuleVersion.run_id == run_id))
        return {r.slot_key: r for r in rows}


async def requests_of(sessions: Sessions, run_id: uuid.UUID, kind: str) -> list[ReviewRequest]:
    async with sessions() as s:
        rows = await s.scalars(
            select(ReviewRequest).where(ReviewRequest.run_id == run_id, ReviewRequest.kind == kind)
        )
        return list(rows)


def empty_search(
    monkeypatch: pytest.MonkeyPatch, *, hybrid_only: bool, hit: str | None = None
) -> None:
    """Search that finds nothing in hybrid mode (and nothing in keyword mode unless `hybrid_only`
    or the query is `hit`)."""
    real = rule_bundle.search_clauses

    async def fake(
        session: Any, embedder: Any, query: str, filters: Any, k: int = 8, *, mode: Any = "hybrid"
    ) -> Any:
        if mode == "hybrid" or (not hybrid_only and query != hit):
            return []
        if hit is not None and query != hit:
            return []
        return await real(session, embedder, query, filters, k, mode=mode)

    monkeypatch.setattr(rule_bundle, "search_clauses", fake)


def add_rule(
    world: World, run_id: uuid.UUID, *, author: str, status: str, hashes: list[str]
) -> RuleVersion:
    return RuleVersion(
        project_id=world.project, slot_key=SLOT, run_id=run_id, input_set_id=world.input_set,
        metric="availability_pct", comparator=">=", threshold={"value": "93.4", "unit": "%"},
        formula_id="vl.availability", input_refs=[], evidence_ids=[world.evidence["SC4"]],
        basis_clause_hashes=hashes, quote=QUOTE, status=status, author=author,
    )  # fmt: skip


async def test_human_revised_rule_is_used_without_extraction(
    world: World, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    async with sessions() as s, s.begin():
        human = add_rule(
            world, world.run_id, author=f"user:{world.user}", status="human_revised", hashes=[]
        )
        s.add(human)
    out = await call_node(world.state(), sessions, deps)
    assert str(human.id) in out["rule_version_ids"]
    assert backend.requests == []
    rules = await rules_of(sessions, world.run_id)
    assert rules[SLOT].status == "human_revised" and rules[SLOT].id == human.id


async def test_approved_rule_with_same_hash_is_reused(
    world: World, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    earlier = world.other_run()
    async with sessions() as s, s.begin():
        old = add_rule(world, earlier, author="llm:x", status="pending_approval",
                       hashes=[hash_clause_text(TARGET)])  # fmt: skip
        s.add(old)
        await s.flush()
        await rules_memory.approve_rule(s, old.id, world.user, run_id=earlier,
                                        approved_at=dt.datetime.now(dt.UTC))  # fmt: skip
    out = await call_node(world.state(), sessions, deps)
    rules = await rules_of(sessions, world.run_id)
    assert rules[SLOT].status == "reused" and rules[SLOT].supersedes_id == old.id
    assert rules[SLOT].evidence_ids == [world.evidence["SC4"]]
    assert out["prep"]["rules"]["reuse"] == 1
    assert "extract_rule" not in tasks(backend)


async def test_changed_basis_revokes_approval_and_extracts_again(
    world: World, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    earlier = world.other_run()
    async with sessions() as s, s.begin():
        old = add_rule(
            world, earlier, author="llm:x", status="pending_approval", hashes=["old-hash"]
        )
        s.add(old)
        await s.flush()
        await rules_memory.approve_rule(s, old.id, world.user, run_id=earlier,
                                        approved_at=dt.datetime.now(dt.UTC))  # fmt: skip
    queue(backend, "extract_rule", draft(world))
    await call_node(world.state(), sessions, deps)
    async with sessions() as s:
        revoked = (await s.scalars(select(Approval).where(Approval.target_id == old.id))).one()
    assert revoked.revoked_reason == "basis_changed"
    assert (await rules_of(sessions, world.run_id))[SLOT].status == "pending_approval"


async def test_empty_search_falls_back_to_keywords(
    world: World,
    sessions: Sessions,
    deps: NodeDeps,
    backend: FakeBackend,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    empty_search(monkeypatch, hybrid_only=True)
    queue(backend, "extract_rule", draft(world))
    await call_node(world.state(), sessions, deps)
    assert (await rules_of(sessions, world.run_id))[SLOT].status == "pending_approval"


async def test_no_evidence_leaves_slot_undeterminable_and_asks_for_missing_types(
    world: World,
    sessions: Sessions,
    deps: NodeDeps,
    backend: FakeBackend,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    empty_search(monkeypatch, hybrid_only=False)
    out = await call_node(world.state(), sessions, deps)
    assert tasks(backend) == [] and out["rule_version_ids"] == []
    async with sessions() as s:
        report = (
            await s.scalars(select(CoverageReport).where(CoverageReport.run_id == world.run_id))
        ).one()
    slot = report.by_type[SLOT_TYPE]["slots"][0]
    assert (slot["status"], slot["reason"]) == ("missing", "no_evidence")
    asked = {
        r.impact["clause_type"] for r in await requests_of(sessions, world.run_id, "missing_type")
    }
    assert asked == ALWAYS | {SLOT_TYPE}
    assert report.slot_template_version == str(load_project("vl").slots_version) == "2"


async def test_missing_type_is_searched_again_by_its_own_words(
    world: World,
    sessions: Sessions,
    deps: NodeDeps,
    backend: FakeBackend,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    empty_search(monkeypatch, hybrid_only=False, hit="interconnector availability")
    queue(backend, "extract_rule", draft(world))
    await call_node(world.state(), sessions, deps)
    assert (await rules_of(sessions, world.run_id))[SLOT].status == "pending_approval"
    asked = {
        r.impact["clause_type"] for r in await requests_of(sessions, world.run_id, "missing_type")
    }
    assert SLOT_TYPE not in asked


async def test_failed_validation_is_retried_once_with_the_errors(
    world: World, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    queue(backend, "extract_rule", bad_quote(world), draft(world))
    await call_node(world.state(), sessions, deps)
    assert tasks(backend) == ["extract_rule", "extract_rule"]
    second = json.loads(backend.requests[1].payload.input)
    assert second["validation_errors"][0]["code"] == "quote_not_in_evidence"
    assert "validation_errors" not in json.loads(backend.requests[0].payload.input)
    assert (await rules_of(sessions, world.run_id))[SLOT].status == "pending_approval"


async def test_second_failure_escalates(
    world: World, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    queue(backend, "extract_rule", bad_quote(world), bad_quote(world))
    queue(backend, "extract_rule_escalated", draft(world))
    await call_node(world.state(), sessions, deps)
    assert tasks(backend) == ["extract_rule", "extract_rule", "extract_rule_escalated"]
    rule = (await rules_of(sessions, world.run_id))[SLOT]
    assert rule.status == "pending_approval" and rule.author == "llm:claude-sonnet-5-5"


async def test_ambiguous_rule_gets_readings_and_needs_human(
    world: World, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    queue(backend, "extract_rule", ambiguous(world))
    queue(backend, "extract_rule_escalated", ambiguous(world))
    await call_node(world.state(), sessions, deps)
    assert tasks(backend) == ["extract_rule", "extract_rule_escalated", "compare_interpretations"]
    rule = (await rules_of(sessions, world.run_id))[SLOT]
    assert rule.status == "needs_human" and len(rule.interpretations) == 2
    [request] = await requests_of(sessions, world.run_id, "interpretation")
    assert request.target_id == rule.id and len(request.options) == 2
    assert request.why == "정전 포함 여부가 두 가지로 읽힌다."


async def test_conflicting_documents_escalate_even_when_the_draft_is_clean(
    migrated_engine: Engine, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    w = World(migrated_engine, [[("SC4", TARGET, SLOT_TYPE)], [("A1", OTHER, SLOT_TYPE)]])
    await w.index(sessions)
    queue(backend, "extract_rule", draft(w))
    queue(backend, "extract_rule_escalated", draft(w))
    await call_node(w.state(), sessions, deps)
    assert tasks(backend) == ["extract_rule", "extract_rule_escalated"]
    assert (await rules_of(sessions, w.run_id))[SLOT].status == "pending_approval"


async def test_rule_depending_on_a_mismatched_reference_needs_human(
    world: World, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    async with sessions() as s, s.begin():
        clause_id = (await s.scalars(select(Clause.id).where(Clause.clause_no == "SC4",
                     Clause.document_version_id == world.versions[0]))).one()  # fmt: skip
        await s.execute(
            text(
                "INSERT INTO clause_refs (from_clause_id, to_clause_no, kind, broken, mismatch, "
                "suggested_target) VALUES (:c, '10.1(k)', 'cross_ref', false, true, '10.1(l)')"
            ),
            {"c": clause_id},
        )
    queue(backend, "extract_rule", draft(world))
    await call_node(world.state(), sessions, deps)
    assert tasks(backend) == ["extract_rule", "compare_interpretations"]
    assert (await rules_of(sessions, world.run_id))[SLOT].status == "needs_human"
    [request] = await requests_of(sessions, world.run_id, "interpretation")
    assert request.why == "cross_reference_mismatch"


async def test_quote_missing_from_the_clause_fails_validation_to_human(
    world: World, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    queue(backend, "extract_rule", bad_quote(world), bad_quote(world))
    queue(backend, "extract_rule_escalated", bad_quote(world))
    await call_node(world.state(), sessions, deps)
    rule = (await rules_of(sessions, world.run_id))[SLOT]
    assert rule.status == "needs_human"
    [request] = await requests_of(sessions, world.run_id, "interpretation") or await requests_of(
        sessions, world.run_id, "rule"
    )
    assert request.why == "validation_failed: quote_not_in_evidence"


async def test_failed_clause_branch_calls_no_llm(
    world: World, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    out = await call_node(world.state(clauses_failed=True), sessions, deps)
    assert backend.requests == [] and out["rule_version_ids"] == []
    assert out["prep"]["rules"]["status"] == "partial"
    assert await requests_of(sessions, world.run_id, "missing_type") == []
    async with sessions() as s:
        report = (
            await s.scalars(select(CoverageReport).where(CoverageReport.run_id == world.run_id))
        ).one()
    assert report.by_type[SLOT_TYPE]["slots"][0]["reason"] == "prep_clauses_failed"


async def test_every_call_is_in_llm_calls(
    world: World, sessions: Sessions, migrated_engine: Engine, backend: FakeBackend
) -> None:
    factory = sessionmaker(migrated_engine)

    @contextmanager
    def scope() -> Any:
        with factory.begin() as s:
            yield s

    deps = NodeDeps(embedder=FakeEmbedder(), call_log=SqlCallLog(scope), llm_backend=backend)
    queue(backend, "extract_rule", bad_quote(world), draft(world))
    await call_node(world.state(), sessions, deps)
    with factory() as s:
        rows = list(s.scalars(select(LlmCall).where(LlmCall.run_id == world.run_id)))
    assert sorted(r.task for r in rows) == sorted(tasks(backend)) and len(rows) == 2
    assert {r.node for r in rows} == {"resolve_rules"}


async def test_second_pass_adds_no_rows(
    world: World, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    queue(backend, "extract_rule", draft(world))
    await call_node(world.state(), sessions, deps)
    calls = len(backend.requests)
    again = await call_node(world.state(), sessions, deps)
    assert len(backend.requests) == calls and again["prep"]["rules"]["reuse"] == 1
    async with sessions() as s:
        count = len(
            (await s.scalars(select(RuleVersion).where(RuleVersion.run_id == world.run_id))).all()
        )
        reports = len(
            (
                await s.scalars(select(CoverageReport).where(CoverageReport.run_id == world.run_id))
            ).all()
        )
    assert (count, reports) == (1, 1)


async def test_a_rejected_rule_is_neither_extracted_again_nor_revived_on_re_entry(
    world: World, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    queue(backend, "extract_rule", draft(world))
    await call_node(world.state(), sessions, deps)
    async with sessions() as s, s.begin():  # what `_reject` writes (D-39 (3))
        rule = await s.scalar(select(RuleVersion).where(RuleVersion.run_id == world.run_id))
        assert rule is not None
        rule.status = "rejected"
    calls = len(backend.requests)
    again = await call_node(world.state(), sessions, deps)
    assert len(backend.requests) == calls
    rules = await rules_of(sessions, world.run_id)
    assert rules[SLOT].status == "rejected" and str(rules[SLOT].id) in again["rule_version_ids"]
    async with sessions() as s:
        count = len(
            (await s.scalars(select(RuleVersion).where(RuleVersion.run_id == world.run_id))).all()
        )
    assert count == 1


# --- always-extract types nobody found (D-43 (4)) ---------------------------------------------


async def ask_then_approve_all(
    world: World, sessions: Sessions, deps: NodeDeps, monkeypatch: pytest.MonkeyPatch
) -> None:
    empty_search(monkeypatch, hybrid_only=False)
    await call_node(world.state(), sessions, deps)
    requests = await requests_of(sessions, world.run_id, "missing_type")
    async with sessions() as s, s.begin():
        ids = []
        for request in requests:
            row = ReviewDecision(
                request_id=request.id, run_id=world.run_id, reviewer_id=world.user,
                action="approve", reason="no such clause", payload=None,
            )  # fmt: skip
            s.add(row)
            await s.flush()
            ids.append(row.id)
        await apply_decisions(
            s, run_id=world.run_id, input_set_id=world.input_set, decision_ids=ids,
            now=dt.datetime.now(dt.UTC),
        )  # fmt: skip


def next_run(world: World, *, versions: list[uuid.UUID]) -> RunState:
    """A later run of the same project over `versions` of the licence documents."""
    run_id, input_set = world.other_run(), uuid.uuid4()
    with world.engine.begin() as conn:
        for version in versions:
            conn.execute(
                text(
                    "INSERT INTO run_inputs (run_id, input_set_id, role, document_version_id, "
                    "sha256, s3_key) VALUES (:r, :i, 'license', :v, 'h', 'k')"
                ),
                {"r": run_id, "i": input_set, "v": version},
            )
    state = world.state()
    return {**state, "run_id": str(run_id), "input_set_id": str(input_set)}  # type: ignore[typeddict-item]


async def test_confirming_a_missing_type_is_kept_for_the_document_set(
    world: World,
    sessions: Sessions,
    deps: NodeDeps,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await ask_then_approve_all(world, sessions, deps, monkeypatch)
    async with sessions() as s:
        stored = list(
            await s.scalars(
                select(MissingTypeApproval).where(MissingTypeApproval.project_id == world.project)
            )
        )
        report = (
            await s.scalars(select(CoverageReport).where(CoverageReport.run_id == world.run_id))
        ).one()
        assert {a.clause_type for a in stored} == ALWAYS | {SLOT_TYPE}
        assert len({a.document_set_hash for a in stored}) == 1
        assert await pending_missing_types(s, world.run_id, world.input_set) == []
    assert all(e["confirmed_absent"] for e in report.by_type.values() if e["missing"])


async def test_a_confirmed_type_is_not_asked_again_for_the_same_documents(
    world: World,
    sessions: Sessions,
    deps: NodeDeps,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await ask_then_approve_all(world, sessions, deps, monkeypatch)
    state = next_run(world, versions=world.versions)
    await call_node(state, sessions, deps)
    assert await requests_of(sessions, uuid.UUID(state["run_id"]), "missing_type") == []
    async with sessions() as s:
        report = (
            await s.scalars(
                select(CoverageReport).where(CoverageReport.run_id == uuid.UUID(state["run_id"]))
            )
        ).one()
    assert report.by_type["termination_event"]["missing"] is True  # still not in the documents
    assert report.by_type["termination_event"]["confirmed_absent"] is True


async def test_a_changed_document_set_asks_again(
    world: World,
    sessions: Sessions,
    deps: NodeDeps,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await ask_then_approve_all(world, sessions, deps, monkeypatch)
    with world.engine.begin() as conn:  # a new version of the same document
        new = conn.execute(
            text(
                "INSERT INTO document_versions (document_id, version_label, language, is_mock, "
                "s3_key, sha256, size, mime) SELECT document_id, 'v2', 'en', true, 'k', :h, 1, "
                "'application/pdf' FROM document_versions WHERE id = :v RETURNING id"
            ),
            {"h": uuid.uuid4().hex, "v": world.versions[0]},
        ).scalar_one()
    state = next_run(world, versions=[*world.versions, new])
    await call_node(state, sessions, deps)
    asked = {
        r.impact["clause_type"]
        for r in await requests_of(sessions, uuid.UUID(state["run_id"]), "missing_type")
    }
    assert asked == ALWAYS | {SLOT_TYPE}


async def test_an_unconfirmed_missing_type_request_is_pending_for_the_gate(
    world: World,
    sessions: Sessions,
    deps: NodeDeps,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    empty_search(monkeypatch, hybrid_only=False)
    await call_node(world.state(), sessions, deps)
    async with sessions() as s:
        pending = await pending_missing_types(s, world.run_id, world.input_set)
    assert {r.impact["clause_type"] for r in pending} == ALWAYS | {SLOT_TYPE}


# --- an extraction whose evidence did not change is not asked again (D-04 follow-up) ----------


def draft_reading(world: World, label: str) -> Interpretation:
    return Interpretation(
        label=label, description="reading", metric="availability_pct", comparator=">=",
        threshold=Threshold(value="93.4", unit="%"), evidence_ids=[world.evidence["SC4"]],
    )  # fmt: skip


async def first_extraction(
    world: World, sessions: Sessions, deps: NodeDeps, backend: FakeBackend, *, ambiguous_one: bool
) -> RuleVersion:
    if ambiguous_one:
        queue(backend, "extract_rule", ambiguous(world))
        queue(backend, "extract_rule_escalated", ambiguous(world))
        backend.queue(
            "compare_interpretations",
            FakeReply(output=InterpretationSet(interpretations=[
                draft_reading(world, "with outages"), draft_reading(world, "without outages"),
            ])),
        )  # fmt: skip
    else:
        queue(backend, "extract_rule", draft(world))
    await call_node(world.state(), sessions, deps)
    return (await rules_of(sessions, world.run_id))[SLOT]


async def test_unchanged_evidence_copies_the_pending_rule_without_a_call(
    world: World, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    source = await first_extraction(world, sessions, deps, backend, ambiguous_one=False)
    calls = len(backend.requests)
    state = next_run(world, versions=world.versions)
    out = await call_node(state, sessions, deps)
    assert len(backend.requests) == calls
    assert out["prep"]["rules"] == {"status": "ok", "reason": None, "work": 0, "reuse": 1}
    copy = (await rules_of(sessions, uuid.UUID(state["run_id"])))[SLOT]
    assert copy.id != source.id and copy.status == "pending_approval"
    # the source is named in the audit event only, so version numbers do not climb per run
    assert copy.supersedes_id is None and copy.threshold == source.threshold
    async with sessions() as s:
        events = (
            await s.scalars(select(AuditEvent).where(AuditEvent.target == str(copy.id)))
        ).all()
    assert [e.event for e in events] == ["rule_extraction_reused"]
    assert events[0].data["copied_from"] == str(source.id)


async def test_a_needs_human_copy_brings_its_readings_and_request(
    world: World, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    source = await first_extraction(world, sessions, deps, backend, ambiguous_one=True)
    assert source.status == "needs_human"
    calls = len(backend.requests)
    state = next_run(world, versions=world.versions)
    await call_node(state, sessions, deps)
    assert len(backend.requests) == calls
    run_id = uuid.UUID(state["run_id"])
    copy = (await rules_of(sessions, run_id))[SLOT]
    assert copy.status == "needs_human" and copy.interpretations == source.interpretations
    [request] = await requests_of(sessions, run_id, "interpretation")
    assert request.target_id == copy.id and request.options is not None


async def test_a_changed_evidence_clause_extracts_again(
    world: World, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    await first_extraction(world, sessions, deps, backend, ambiguous_one=False)
    with world.engine.begin() as conn:  # a clause that is in the bundle but not cited
        conn.execute(text("UPDATE clauses SET text_hash = 'changed' WHERE clause_no = 'SC5'"))
    queue(backend, "extract_rule", draft(world))
    state = next_run(world, versions=world.versions)
    out = await call_node(state, sessions, deps)
    assert out["prep"]["rules"]["work"] == 1 and out["prep"]["rules"]["reuse"] == 0
    assert tasks(backend).count("extract_rule") == 2


async def test_a_changed_prompt_extracts_again(
    world: World,
    sessions: Sessions,
    deps: NodeDeps,
    backend: FakeBackend,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await first_extraction(world, sessions, deps, backend, ambiguous_one=False)
    real = resolve_rules.prompt_for

    def newer(spec: Any) -> Any:
        prompt = real(spec)
        return type("P", (), {"version": prompt.version + "-new"})()

    monkeypatch.setattr(resolve_rules, "prompt_for", newer)
    queue(backend, "extract_rule", draft(world))
    out = await call_node(next_run(world, versions=world.versions), sessions, deps)
    assert out["prep"]["rules"]["work"] == 1


async def test_a_rejected_extraction_is_not_copied(
    world: World, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    source = await first_extraction(world, sessions, deps, backend, ambiguous_one=False)
    async with sessions() as s, s.begin():
        (await s.get(RuleVersion, source.id)).status = "rejected"  # type: ignore[union-attr]
    queue(backend, "extract_rule", draft(world))
    out = await call_node(next_run(world, versions=world.versions), sessions, deps)
    assert out["prep"]["rules"]["work"] == 1 and out["prep"]["rules"]["reuse"] == 0


async def reject(sessions: Sessions, world: World, rule: RuleVersion, run_id: uuid.UUID) -> None:
    async with sessions() as s, s.begin():
        request = ReviewRequest(
            run_id=run_id, input_set_id=world.input_set, kind="rule", target_id=rule.id,
            why="needs_human", status="resolved",
        )  # fmt: skip
        s.add(request)
        await s.flush()
        s.add(
            ReviewDecision(
                request_id=request.id,
                run_id=run_id,
                reviewer_id=world.user,
                action="reject",
                reason="wrong threshold",
                payload=None,
            )
        )
        (await s.get(RuleVersion, rule.id)).status = "rejected"  # type: ignore[union-attr]


async def test_a_rejected_copy_stops_its_siblings_from_being_copied(
    world: World, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    await first_extraction(world, sessions, deps, backend, ambiguous_one=False)  # A
    second = next_run(world, versions=world.versions)
    await call_node(second, sessions, deps)  # B, a copy of A
    copy = (await rules_of(sessions, uuid.UUID(second["run_id"])))[SLOT]
    await reject(sessions, world, copy, uuid.UUID(second["run_id"]))
    calls = tasks(backend).count("extract_rule")
    queue(backend, "extract_rule", draft(world))
    out = await call_node(next_run(world, versions=world.versions), sessions, deps)
    assert tasks(backend).count("extract_rule") == calls + 1
    assert out["prep"]["rules"]["work"] == 1 and out["prep"]["rules"]["reuse"] == 0


async def test_a_changed_slot_definition_extracts_again(
    world: World, sessions: Sessions, deps: NodeDeps, backend: FakeBackend,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    await first_extraction(world, sessions, deps, backend, ambiguous_one=False)
    base = load_project("vl")
    slots = [s.model_copy(update={"query": "a different query"}) for s in base.slots
             if s.slot_key == SLOT]  # fmt: skip
    changed = base.model_copy(update={"slots": slots})
    monkeypatch.setattr(resolve_rules, "load_project", lambda _key: changed)
    queue(backend, "extract_rule", draft(world))
    out = await call_node(next_run(world, versions=world.versions), sessions, deps)
    assert out["prep"]["rules"]["work"] == 1 and out["prep"]["rules"]["reuse"] == 0


async def test_changed_project_metrics_extract_again(
    world: World, sessions: Sessions, deps: NodeDeps, backend: FakeBackend,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    await first_extraction(world, sessions, deps, backend, ambiguous_one=False)
    base = load_project("vl")
    metrics = [m.model_copy(update={"unit": "changed"}) for m in base.metrics]
    changed = base.model_copy(
        update={"metrics": metrics, "slots": [s for s in base.slots if s.slot_key == SLOT]}
    )
    monkeypatch.setattr(resolve_rules, "load_project", lambda _key: changed)
    queue(backend, "extract_rule", draft(world))
    out = await call_node(next_run(world, versions=world.versions), sessions, deps)
    assert out["prep"]["rules"]["work"] == 1 and out["prep"]["rules"]["reuse"] == 0


async def test_a_cited_clause_flag_change_extracts_again(
    world: World, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    await first_extraction(world, sessions, deps, backend, ambiguous_one=False)
    with world.engine.begin() as conn:  # the reference check reads this flag
        conn.execute(
            text(
                "INSERT INTO clause_refs (id, from_clause_id, to_clause_no, kind, broken, "
                "mismatch) SELECT gen_random_uuid(), id, '9.9', 'cross_ref', true, false "
                "FROM clauses WHERE clause_no = 'SC4'"
            )
        )
    queue(backend, "extract_rule", draft(world))
    out = await call_node(next_run(world, versions=world.versions), sessions, deps)
    assert out["prep"]["rules"]["work"] == 1


async def test_human_and_approved_rules_do_not_take_the_copy_path(
    world: World, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    # An approved earlier rule: reused through long-term memory, linked by supersedes_id.
    source = await first_extraction(world, sessions, deps, backend, ambiguous_one=False)
    async with sessions() as s, s.begin():
        await rules_memory.approve_rule(
            s, source.id, world.user, run_id=world.run_id, approved_at=dt.datetime.now(dt.UTC)
        )
    state = next_run(world, versions=world.versions)
    await call_node(state, sessions, deps)
    reused = (await rules_of(sessions, uuid.UUID(state["run_id"])))[SLOT]
    assert reused.status == "reused" and reused.supersedes_id == source.id
    async with sessions() as s:
        events = await s.scalars(select(AuditEvent).where(AuditEvent.target == str(reused.id)))
        assert [e.event for e in events] == []
    # A human-revised rule of the run wins over everything.
    third = next_run(world, versions=world.versions)
    async with sessions() as s, s.begin():
        human = add_rule(
            world, uuid.UUID(third["run_id"]), author=f"user:{world.user}",
            status="human_revised", hashes=[],
        )  # fmt: skip
        human.input_set_id = uuid.UUID(third["input_set_id"])
        s.add(human)
    calls = len(backend.requests)
    await call_node(third, sessions, deps)
    got = (await rules_of(sessions, uuid.UUID(third["run_id"])))[SLOT]
    assert got.id == human.id and len(backend.requests) == calls


# --- a type no verdict reads is recorded and nobody is asked about it (D-04 follow-up, D-54) ---

REF_TYPE = "change_in_law"
REF_TEXT = "In a change in law the availability target is at least 93.4% as before."


@pytest.fixture
async def ref_world(migrated_engine: Engine, sessions: Sessions) -> World:
    w = World(
        migrated_engine,
        [[("SC4", TARGET, SLOT_TYPE), ("SC6", REF_TEXT, REF_TYPE)]],
    )
    await w.index(sessions)
    return w


def ref_draft(world: World, **over: Any) -> RuleDraft:
    return draft(world, "SC6", slot_key=REF_TYPE, **over)


def queue_both(backend: FakeBackend, world: World, *, config_ambiguous: bool = False) -> None:
    queue(backend, "extract_rule", ambiguous(world) if config_ambiguous else draft(world))
    queue(
        backend,
        "extract_rule",
        ref_draft(world, ambiguous=True, ambiguity_note="두 가지로 읽힌다."),
    )


async def test_reference_slot_is_defined_by_code_and_config_slots_never_are() -> None:
    config = load_project("vl")
    slots = rule_bundle.build_slot_set(config, resolve_rules.load_clause_types(), {REF_TYPE})
    flags = {s.slot_key: rule_bundle.is_reference_only(s, config) for s in slots}
    assert flags[REF_TYPE] is True
    configured = {s.slot_key for s in config.slots}
    assert configured and not any(flags[k] for k in configured)
    at = load_project("at")
    assert not any(
        rule_bundle.is_reference_only(s, at)
        for s in rule_bundle.build_slot_set(at, resolve_rules.load_clause_types(), set())
        if not s.synthetic
    )


async def test_ambiguous_reference_slot_costs_one_haiku_call_and_no_request(
    ref_world: World, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    queue_both(backend, ref_world)
    out = await call_node(ref_world.state(), sessions, deps)
    # one read for the configured slot, one for the reference slot; nothing else
    assert tasks(backend) == ["extract_rule", "extract_rule"]
    rules = await rules_of(sessions, ref_world.run_id)
    assert rules[REF_TYPE].status == "needs_human"
    for kind in ("rule", "interpretation"):
        assert [
            r for r in await requests_of(sessions, ref_world.run_id, kind)
            if r.target_id == rules[REF_TYPE].id
        ] == []  # fmt: skip
    # the rule row stays, but the state carries only the rule a verdict reads
    assert out["rule_version_ids"] == [str(rules[SLOT].id)]


async def test_failed_validation_of_a_reference_slot_does_not_escalate(
    ref_world: World, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    queue(backend, "extract_rule", draft(ref_world))
    bad = ref_draft(ref_world, quote="availability is guaranteed at 93.4% always")
    queue(backend, "extract_rule", bad, bad)  # first read and its one retry
    await call_node(ref_world.state(), sessions, deps)
    assert tasks(backend) == ["extract_rule"] * 3
    rules = await rules_of(sessions, ref_world.run_id)
    assert rules[REF_TYPE].status == "needs_human"
    assert await requests_of(sessions, ref_world.run_id, "interpretation") == []


async def test_a_failed_reference_read_asks_nobody(
    ref_world: World, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    queue(backend, "extract_rule", draft(ref_world))
    backend.queue("extract_rule", *(FakeReply(error=LlmFailed("down")) for _ in range(6)))
    await call_node(ref_world.state(), sessions, deps)
    assert REF_TYPE not in await rules_of(sessions, ref_world.run_id)
    assert not [
        r for r in await requests_of(sessions, ref_world.run_id, "rule") if r.why == "llm_failed"
    ]


async def test_configured_slot_still_escalates_and_asks(
    ref_world: World, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    queue_both(backend, ref_world, config_ambiguous=True)
    queue(backend, "extract_rule_escalated", ambiguous(ref_world))
    backend.queue(
        "compare_interpretations",
        FakeReply(output=InterpretationSet(interpretations=[
            draft_reading(ref_world, "with outages"), draft_reading(ref_world, "without outages"),
        ])),
    )  # fmt: skip
    await call_node(ref_world.state(), sessions, deps)
    assert tasks(backend).count("extract_rule_escalated") == 1
    assert tasks(backend).count("compare_interpretations") == 1
    rules = await rules_of(sessions, ref_world.run_id)
    [request] = await requests_of(sessions, ref_world.run_id, "interpretation")
    assert request.target_id == rules[SLOT].id


async def test_gate_does_not_ask_for_a_reference_rule(
    ref_world: World, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    queue_both(backend, ref_world)
    out = await call_node(ref_world.state(), sessions, deps)
    ids = [uuid.UUID(i) for i in out["rule_version_ids"]]
    rules = await rules_of(sessions, ref_world.run_id)
    async with sessions() as s:
        unapproved = await unapproved_rules(s, ids)
    # the configured slot's rule still waits for a person; the reference rule is not counted
    assert [r.slot_key for r in unapproved] == [SLOT]
    assert rules[REF_TYPE].id not in ids


async def test_coverage_marks_the_reference_slot(
    ref_world: World, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    queue_both(backend, ref_world)
    await call_node(ref_world.state(), sessions, deps)
    async with sessions() as s:
        report = (
            await s.scalars(select(CoverageReport).where(CoverageReport.run_id == ref_world.run_id))
        ).one()
    [ref_slot] = report.by_type[REF_TYPE]["slots"]
    assert ref_slot["reason"] == "reference_only" and ref_slot["reference_only"] is True
    assert ref_slot["rule_version_id"] is not None
    assert report.by_type[SLOT_TYPE]["slots"][0]["reference_only"] is False
    assert report.by_type[SLOT_TYPE]["slots"][0]["reason"] is None


async def test_reference_rule_never_reaches_long_term_memory_and_is_copied_next_run(
    ref_world: World, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    queue_both(backend, ref_world)
    await call_node(ref_world.state(), sessions, deps)
    ref_id = (await rules_of(sessions, ref_world.run_id))[REF_TYPE].id
    async with sessions() as s:
        approvals = (await s.scalars(select(Approval).where(Approval.target_id == ref_id))).all()
    assert list(approvals) == []
    calls = len(backend.requests)
    state = next_run(ref_world, versions=ref_world.versions)
    out = await call_node(state, sessions, deps)
    assert len(backend.requests) == calls  # the second run read nothing
    assert out["prep"]["rules"]["work"] == 0
    copy = (await rules_of(sessions, uuid.UUID(state["run_id"])))[REF_TYPE]
    assert copy.status == "needs_human"
    assert str(copy.id) not in out["rule_version_ids"]
    for kind in ("rule", "interpretation"):
        asked = await requests_of(sessions, uuid.UUID(state["run_id"]), kind)
        assert all(r.target_id != copy.id for r in asked)
