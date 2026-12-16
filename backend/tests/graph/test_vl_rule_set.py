"""D-43 (2) and (3): the two VL slots, the model assumption rule made by code from the mapping,
and the `check_xref` step of `resolve_rules`. Clause and cell texts are invented MOCK data."""

import datetime as dt
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.db.models import ReviewRequest, RuleVersion
from covlens.domain.config import load_clause_types, load_project
from covlens.graph import review_store
from covlens.graph.deps import NodeDeps
from covlens.graph.rule_bundle import build_slot_set
from covlens.llm.calllog import InMemoryCallLog
from covlens.llm.fake import FakeBackend, FakeReply
from covlens.llm.schemas import RuleDraft, Threshold, XrefCheck, XrefCheckItem
from covlens.search.chunks import ClauseText, store_clause_chunks
from covlens.search.embedder import FakeEmbedder
from graph.test_resolve_rules import (
    SLOT_TYPE,
    World,
    call_node,
    requests_of,
    rules_of,
    tasks,
)

Sessions = async_sessionmaker[AsyncSession]
BOTH = (
    "The Interconnector minimum availability is at least 80% of the maximum and the "
    "availability target is at least 93.4% in each year, see clause 10.1(k)."
)
QUOTE_MIN = "minimum availability is at least 80%"
QUOTE_TARGET = "availability target is at least 93.4%"
GUARANTEE = "The guarantee shall be provided by the seller."


@pytest.fixture
def backend() -> FakeBackend:
    return FakeBackend()


@pytest.fixture
def deps(backend: FakeBackend) -> NodeDeps:
    return NodeDeps(embedder=FakeEmbedder(), call_log=InMemoryCallLog(), llm_backend=backend)


def rule_draft(world: World, slot: str, formula: str, quote: str, value: str) -> RuleDraft:
    return RuleDraft(
        slot_key=slot,
        metric="availability_pct",
        comparator=">=",
        threshold=Threshold(value=value, unit="%"),
        formula_id=formula,
        input_refs=["availability_pct"],
        quote=quote,
        evidence_ids=[world.evidence["SC4"]],
    )


def queue_both(backend: FakeBackend, world: World) -> None:
    backend.queue(
        "extract_rule",
        FakeReply(
            output=rule_draft(world, "availability_minimum", "vl.margin_to_min", QUOTE_MIN, "80")
        ),
        FakeReply(
            output=rule_draft(world, "availability_target", "vl.target_gap", QUOTE_TARGET, "93.4")
        ),
    )


async def make_world(
    engine: Engine, sessions: Sessions, clauses: list[tuple[str, str, str | None]]
) -> World:
    world = World(engine, [clauses])
    async with sessions() as s, s.begin():
        rows = (
            await s.execute(
                text("SELECT id, text FROM clauses WHERE document_version_id = :v"),
                {"v": world.versions[0]},
            )
        ).all()
        await store_clause_chunks(
            s, FakeEmbedder(), [ClauseText(clause_id=r[0], text=r[1]) for r in rows]
        )
    return world


async def add_ref(sessions: Sessions, world: World, to_no: str, **flags: bool) -> uuid.UUID:
    async with sessions() as s, s.begin():
        row = (
            await s.execute(
                text(
                    "SELECT a.id, b.id FROM clauses a, clauses b WHERE a.document_version_id = :v "
                    "AND b.document_version_id = :v AND a.clause_no = 'SC4' AND b.clause_no = :t"
                ),
                {"v": world.versions[0], "t": to_no},
            )
        ).one()
        return (
            await s.execute(
                text(
                    "INSERT INTO clause_refs (from_clause_id, to_clause_id, to_clause_no, kind, "
                    "broken, "
                    "mismatch, suggested_target) VALUES (:f, :t, :n, 'cross_ref', false, :m, NULL) "
                    "RETURNING id"
                ),
                {"f": row[0], "t": row[1], "n": to_no, "m": flags.get("mismatch", False)},
            )
        ).scalar_one()


def reply_xref(ref_id: uuid.UUID, *, matches: bool) -> FakeReply:
    item = XrefCheckItem(
        ref_id=str(ref_id),
        matches=matches,
        mismatch_reason="" if matches else "모의: 인용 문장과 대상 조항의 내용이 다르다.",
        suggested_target=None if matches else "10.1(l)",
    )
    return FakeReply(output=XrefCheck(checks=[item]))


# --- the two slots ---------------------------------------------------------------------------


def test_vl_config_has_the_minimum_and_the_target_slot() -> None:
    config = load_project("vl")
    slots = {s.slot_key: s for s in config.slots}
    assert set(slots) == {"availability_minimum", "availability_target"}
    assert {s.clause_type for s in slots.values()} == {SLOT_TYPE}
    ids = {k: config.formulas[s.expected_formula or ""] for k, s in slots.items()}
    assert ids == {
        "availability_minimum": "vl.margin_to_min",
        "availability_target": "vl.target_gap",
    }
    assert slots["availability_minimum"].query != slots["availability_target"].query
    assert config.slots_version == 2
    assert config.model_assumption_metrics == ["availability_pct"]


def test_slot_set_carries_the_expected_formula_id() -> None:
    slots = build_slot_set(load_project("vl"), load_clause_types(), set())
    formulas = {s.slot_key: s.expected_formula for s in slots if s.expected_formula}
    assert formulas == {
        "availability_minimum": "vl.margin_to_min",
        "availability_target": "vl.target_gap",
    }


async def test_one_clause_gives_a_rule_for_each_slot(
    migrated_engine: Engine, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    world = await make_world(
        migrated_engine, sessions, [("SC4", BOTH, SLOT_TYPE), ("10.1(k)", GUARANTEE, None)]
    )
    queue_both(backend, world)
    out = await call_node(world.state(), sessions, deps)
    rules = await rules_of(sessions, world.run_id)
    assert rules["availability_minimum"].formula_id == "vl.margin_to_min"
    assert rules["availability_minimum"].threshold["value"] == "80"
    assert rules["availability_target"].formula_id == "vl.target_gap"
    assert rules["availability_target"].threshold["value"] == "93.4"
    assert {r.status for r in rules.values()} == {"pending_approval"}
    assert len(out["rule_version_ids"]) == 2
    # The prompt tells the model which formula the slot is read for.
    sent = [r.payload.fixed_context for r in backend.requests if r.spec.name == "extract_rule"]
    assert '"expected_formula": "vl.margin_to_min"' in sent[0]
    assert '"expected_formula": "vl.target_gap"' in sent[1]


# --- the model assumption rule ---------------------------------------------------------------


def add_model(
    world: World, engine: Engine, *, value: str = "0.95", status: str | None = "proposed"
) -> tuple[uuid.UUID, uuid.UUID | None]:
    """A model file in the input set with the availability cell, and its mapping."""
    with engine.begin() as conn:
        doc = conn.execute(
            text(
                "INSERT INTO documents (project_id, role, title) "
                "VALUES (:p, 'model', 'MOCK_model') "
                "RETURNING id"
            ),
            {"p": world.project},
        ).scalar_one()
        version = conn.execute(
            text(
                "INSERT INTO document_versions (document_id, version_label, language, is_mock, "
                "s3_key, "
                "sha256, size, mime) VALUES (:d, 'v1', 'en', true, 'k', :h, 1, 'application/x') "
                "RETURNING id"
            ),
            {"d": doc, "h": uuid.uuid4().hex},
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO run_inputs (run_id, input_set_id, role, document_version_id, sha256, "
                "s3_key) VALUES (:r, :i, 'model', :v, 'h', 'k')"
            ),
            {"r": world.run_id, "i": world.input_set, "v": version},
        )
        cell = conn.execute(
            text(
                "INSERT INTO model_cells (document_version_id, sheet, cell, row_label, value_num, "
                "unit) VALUES (:v, 'Assumptions', 'C8', 'Availability', :n, 'ratio') RETURNING id"
            ),
            {"v": version, "n": value},
        ).scalar_one()
        mapping = None
        if status is not None:
            mapping = conn.execute(
                text(
                    "INSERT INTO cell_mappings (project_id, metric, model_cell_id, status) "
                    "VALUES (:p, 'availability_pct', :c, :s) RETURNING id"
                ),
                {"p": world.project, "c": cell, "s": status},
            ).scalar_one()
    return version, mapping


@pytest.fixture
async def bare_world(migrated_engine: Engine, sessions: Sessions) -> World:
    return World(migrated_engine, [])


@pytest.mark.parametrize(
    ("mapping_status", "rule_status"),
    [("approved", "reused"), ("run_approved", "run_approved"), ("proposed", "pending_approval")],
)
async def test_mapping_makes_the_model_assumption_rule_without_the_model(
    bare_world: World,
    migrated_engine: Engine,
    sessions: Sessions,
    deps: NodeDeps,
    backend: FakeBackend,
    mapping_status: str,
    rule_status: str,
) -> None:
    version, mapping = add_model(bare_world, migrated_engine, status=mapping_status)
    out = await call_node(bare_world.state(), sessions, deps)
    rule = (await rules_of(sessions, bare_world.run_id))["availability_pct_model_assumption"]
    assert rule.formula_id == "vl.model_deviation"
    assert (rule.metric, rule.comparator, rule.threshold) == (
        "availability_pct",
        "==",
        {"value": "0.95", "unit": "ratio"},
    )
    assert rule.evidence_ids == [f"cell:{version}:Assumptions!C8"]
    assert rule.status == rule_status
    assert rule.author == f"mapping:{mapping}"
    assert str(rule.id) in out["rule_version_ids"]
    assert backend.requests == []  # no model call made the rule


async def test_no_mapping_gives_no_model_assumption_rule(
    bare_world: World, migrated_engine: Engine, sessions: Sessions, deps: NodeDeps
) -> None:
    add_model(bare_world, migrated_engine, status=None)
    await call_node(bare_world.state(), sessions, deps)
    assert "availability_pct_model_assumption" not in await rules_of(sessions, bare_world.run_id)


async def test_a_run_without_a_model_file_gives_no_model_assumption_rule(
    bare_world: World, sessions: Sessions, deps: NodeDeps
) -> None:
    await call_node(bare_world.state(), sessions, deps)
    assert "availability_pct_model_assumption" not in await rules_of(sessions, bare_world.run_id)


async def test_a_rejected_mapping_gives_no_rule_and_a_changed_value_gives_a_new_version(
    bare_world: World, migrated_engine: Engine, sessions: Sessions, deps: NodeDeps
) -> None:
    _, mapping = add_model(bare_world, migrated_engine, status="proposed")
    await call_node(bare_world.state(), sessions, deps)
    first = (await rules_of(sessions, bare_world.run_id))["availability_pct_model_assumption"]

    # The same pass again changes nothing.
    again = await call_node(bare_world.state(), sessions, deps)
    assert str(first.id) in again["rule_version_ids"]

    # The mapping is approved: the status follows, as a new version of the rule.
    with migrated_engine.begin() as conn:
        conn.execute(
            text("UPDATE cell_mappings SET status = 'approved' WHERE id = :m"), {"m": mapping}
        )
    out = await call_node(bare_world.state(), sessions, deps)
    async with sessions() as s:
        newest = (
            await s.scalars(
                select(RuleVersion)
                .where(
                    RuleVersion.run_id == bare_world.run_id,
                    RuleVersion.slot_key == "availability_pct_model_assumption",
                )
                .order_by(RuleVersion.created_at.desc())
            )
        ).first()
    assert newest is not None and newest.id != first.id
    assert (newest.status, newest.supersedes_id) == ("reused", first.id)
    assert (
        str(newest.id) in out["rule_version_ids"] and str(first.id) not in out["rule_version_ids"]
    )

    # The mapping is rejected: the rule is not used.
    async with sessions() as s, s.begin():
        s.add(
            ReviewRequest(
                run_id=bare_world.run_id,
                input_set_id=bare_world.input_set,
                kind="mapping",
                target_id=mapping,
                why="pending_approval",
                status="rejected",
            )
        )
    out = await call_node(bare_world.state(), sessions, deps)
    assert str(newest.id) not in out["rule_version_ids"]


async def test_the_model_assumption_rule_is_not_counted_as_an_unapproved_rule(
    bare_world: World, migrated_engine: Engine, sessions: Sessions, deps: NodeDeps
) -> None:
    add_model(bare_world, migrated_engine, status="proposed")
    out = await call_node(bare_world.state(), sessions, deps)
    ids = [uuid.UUID(i) for i in out["rule_version_ids"]]
    assert ids
    async with sessions() as s:
        assert await review_store.unapproved_rules(s, ids) == []  # the mapping request asks


# --- the cross reference check ---------------------------------------------------------------

REFERENCED = [("SC4", BOTH, SLOT_TYPE), ("10.1(k)", GUARANTEE, None)]


async def test_a_reference_that_does_not_fit_goes_into_the_approval_request_of_the_rule(
    migrated_engine: Engine, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    world = await make_world(migrated_engine, sessions, REFERENCED)
    ref = await add_ref(sessions, world, "10.1(k)")
    queue_both(backend, world)
    backend.queue("check_xref", reply_xref(ref, matches=False))
    out = await call_node(world.state(), sessions, deps)
    assert tasks(backend).count("check_xref") == 1
    rules = await rules_of(sessions, world.run_id)
    # No note row: the rule keeps its own status and its request says why.
    assert not any(k.endswith(":xref") for k in rules)
    assert rules["availability_minimum"].status == "pending_approval"
    assert await requests_of(sessions, world.run_id, "interpretation") == []
    # Both VL slots cite the clause, so each rule has exactly one request.
    requests = await requests_of(sessions, world.run_id, "rule")
    assert {r.why for r in requests} == {"cross_reference_mismatch"}
    assert sorted(str(r.target_id) for r in requests) == sorted(
        str(rules[k].id) for k in ("availability_minimum", "availability_target")
    )
    [request] = [r for r in requests if r.target_id == rules["availability_minimum"].id]
    assert request.options is None
    assert request.impact["cross_references"][0]["suggested"] == "10.1(l)"
    assert str(rules["availability_minimum"].id) in out["rule_version_ids"]
    # The general approval request does not add a second one for the same rule.
    async with sessions() as s, s.begin():
        await review_store.ensure_requests(
            s, run_id=world.run_id, input_set_id=world.input_set, project_id=world.project,
            reference_date=dt.date(2025, 12, 31),
            rule_ids=[uuid.UUID(i) for i in out["rule_version_ids"]],
        )  # fmt: skip
    assert len(await requests_of(sessions, world.run_id, "rule")) == 2


async def test_the_same_pair_is_checked_once_in_a_run(
    migrated_engine: Engine, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    """Both VL slots cite SC4, which cites 10.1(k): one call, and both rules get the answer."""
    world = await make_world(migrated_engine, sessions, REFERENCED)
    ref = await add_ref(sessions, world, "10.1(k)")
    queue_both(backend, world)
    backend.queue("check_xref", reply_xref(ref, matches=False))
    await call_node(world.state(), sessions, deps)
    assert tasks(backend).count("check_xref") == 1
    requests = await requests_of(sessions, world.run_id, "rule")
    assert len(requests) == 2


async def test_a_reference_the_code_check_flagged_goes_to_a_person_without_a_call(
    migrated_engine: Engine, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    world = await make_world(migrated_engine, sessions, REFERENCED)
    async with sessions() as s, s.begin():
        row = (
            await s.execute(
                text(
                    "SELECT a.id, b.id FROM clauses a, clauses b WHERE a.document_version_id = :v "
                    "AND b.document_version_id = :v AND a.clause_no = 'SC4' "
                    "AND b.clause_no = '10.1(k)'"
                ),
                {"v": world.versions[0]},
            )
        ).one()
        await s.execute(
            text(
                "INSERT INTO clause_refs (from_clause_id, to_clause_id, to_clause_no, kind, "
                "broken, "
                "mismatch, suggested_target) VALUES (:f, :t, '10.1(k)', 'cross_ref', false, true, "
                "'10.1(l)')"
            ),
            {"f": row[0], "t": row[1]},
        )
    queue_both(backend, world)
    await call_node(world.state(), sessions, deps)
    assert "check_xref" not in tasks(backend)
    rules = await rules_of(sessions, world.run_id)
    assert rules["availability_minimum"].status == "needs_human"  # the existing behaviour


async def test_a_failed_check_call_warns_and_keeps_the_rule(
    migrated_engine: Engine, sessions: Sessions, deps: NodeDeps, backend: FakeBackend
) -> None:
    from covlens.llm.errors import LlmFailed

    world = await make_world(migrated_engine, sessions, REFERENCED)
    await add_ref(sessions, world, "10.1(k)")
    queue_both(backend, world)
    backend.queue("check_xref", *(FakeReply(error=LlmFailed("down")) for _ in range(6)))
    out: dict[str, Any] = await call_node(world.state(), sessions, deps)
    codes = {w["code"] for w in out["warnings"]}
    assert "xref_check_failed" in codes
    assert (await rules_of(sessions, world.run_id))[
        "availability_minimum"
    ].status == "pending_approval"
