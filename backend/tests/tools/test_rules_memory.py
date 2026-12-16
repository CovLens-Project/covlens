import datetime as dt
import uuid
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.db.models import Approval, ReviewDecision, ReviewRequest, RuleVersion
from covlens.tools import rules_memory

NOW = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
SLOT = "availability_minimum"


@pytest.fixture
async def world(sessions: async_sessionmaker[AsyncSession]) -> AsyncIterator[dict[str, uuid.UUID]]:
    tag = uuid.uuid4().hex[:8]
    async with sessions() as s:
        project = (
            await s.execute(
                text(
                    "INSERT INTO projects (code, name, language, config_key) "
                    "VALUES (:c, 'MOCK_p', 'en', 'vl') RETURNING id"
                ),
                {"c": f"RM{tag}"},
            )
        ).scalar_one()
        user = (
            await s.execute(
                text(
                    "INSERT INTO users (email, password_hash, role, display_name) "
                    "VALUES (:e, 'h', 'reviewer', 'u') RETURNING id"
                ),
                {"e": f"{tag}@x.test"},
            )
        ).scalar_one()
        start = dt.date(2000, 1, 1) + dt.timedelta(days=uuid.uuid4().int % 100_000)
        run = (
            await s.execute(
                text(
                    "INSERT INTO runs (project_id, run_no, period_start, period_end, tz, "
                    "reference_date, status, missing, requested_by) VALUES "
                    "(:p, :n, :s, :e, 'UTC', :e, 'queued', '{}', :u) RETURNING id"
                ),
                {"p": project, "n": f"R-{tag}", "s": start, "e": start, "u": user},
            )
        ).scalar_one()
        await s.commit()
    yield {"project": project, "user": user, "run": run}


async def add_rule(
    s: AsyncSession, w: dict[str, uuid.UUID], hashes: list[str], slot: str = SLOT
) -> uuid.UUID:
    rule = RuleVersion(
        project_id=w["project"],
        slot_key=slot,
        run_id=w["run"],
        input_set_id=uuid.uuid4(),
        metric="availability",
        comparator=">=",
        threshold={"value": "80"},
        formula_id="vl.availability",
        input_refs=[],
        evidence_ids=["clause:x:1"],
        basis_clause_hashes=hashes,
        status="pending_approval",
        author="llm",
    )
    s.add(rule)
    await s.flush()
    return rule.id


async def approved(
    s: AsyncSession,
    w: dict[str, uuid.UUID],
    hashes: list[str],
    slot: str = SLOT,
    at: dt.datetime = NOW,
) -> uuid.UUID:
    rule_id = await add_rule(s, w, hashes, slot)
    await rules_memory.approve_rule(s, rule_id, w["user"], run_id=w["run"], approved_at=at)
    return rule_id


async def test_count_counts_only_active_approvals_of_the_project(
    sessions: async_sessionmaker[AsyncSession], world: dict[str, uuid.UUID]
) -> None:
    async with sessions() as s:
        assert await rules_memory.count(s, world["project"]) == 0
        await approved(s, world, ["h1"])
        await approved(s, world, ["h2"], slot="other")
        await add_rule(s, world, ["h3"], slot="never_approved")
        assert await rules_memory.count(s, world["project"]) == 2
        assert await rules_memory.count(s, uuid.uuid4()) == 0
        await rules_memory.get(s, world["project"], "other", {"changed"})  # revokes it
        assert await rules_memory.count(s, world["project"]) == 1


async def test_get_reuses_when_all_basis_hashes_are_present(
    sessions: async_sessionmaker[AsyncSession], world: dict[str, uuid.UUID]
) -> None:
    async with sessions() as s:
        rule_id = await approved(s, world, ["h1", "h2"])
        # More clauses than the basis (a new version with extra text) is still a reuse.
        got = await rules_memory.get(s, world["project"], SLOT, {"h1", "h2", "h9"})
    assert got is not None and got.id == rule_id


async def test_get_without_approval_returns_none(
    sessions: async_sessionmaker[AsyncSession], world: dict[str, uuid.UUID]
) -> None:
    async with sessions() as s:
        await add_rule(s, world, ["h1"])
        assert await rules_memory.get(s, world["project"], SLOT, {"h1"}) is None


async def test_rejected_rule_is_never_reused_or_counted(
    sessions: async_sessionmaker[AsyncSession], world: dict[str, uuid.UUID]
) -> None:
    async with sessions() as s:
        rejected_id = await add_rule(s, world, ["h1"])  # no approval: the normal case
        (await s.get(RuleVersion, rejected_id)).status = "rejected"  # type: ignore[union-attr]
        assert await rules_memory.get(s, world["project"], SLOT, {"h1"}) is None
        # Even a stray approval row cannot bring a rejected rule back.
        await rules_memory.approve_rule(
            s, rejected_id, world["user"], run_id=world["run"], approved_at=NOW
        )
        assert await rules_memory.get(s, world["project"], SLOT, {"h1"}) is None
        assert await rules_memory.count(s, world["project"]) == 0


async def test_get_revokes_with_basis_changed_when_a_hash_differs(
    sessions: async_sessionmaker[AsyncSession], world: dict[str, uuid.UUID]
) -> None:
    async with sessions() as s:
        rule_id = await approved(s, world, ["h1", "h2"])
        assert await rules_memory.get(s, world["project"], SLOT, {"h1", "h2-new"}) is None
        approval = (
            await s.execute(
                Approval.__table__.select().where(Approval.target_id == rule_id)  # type: ignore[attr-defined]
            )
        ).one()
        assert approval.revoked_reason == "basis_changed"
        # The revoked approval is not reused later even if the old text comes back.
        assert await rules_memory.get(s, world["project"], SLOT, {"h1", "h2"}) is None


async def test_approval_without_basis_hashes_cannot_be_reused(
    sessions: async_sessionmaker[AsyncSession], world: dict[str, uuid.UUID]
) -> None:
    async with sessions() as s:
        await approved(s, world, [])
        assert await rules_memory.get(s, world["project"], SLOT, {"h1"}) is None


async def test_get_uses_the_newest_approval_of_the_slot(
    sessions: async_sessionmaker[AsyncSession], world: dict[str, uuid.UUID]
) -> None:
    async with sessions() as s:
        await approved(s, world, ["old"], at=NOW)
        newest = await approved(s, world, ["new"], at=NOW + dt.timedelta(days=1))
        got = await rules_memory.get(s, world["project"], SLOT, {"new", "old"})
    assert got is not None and got.id == newest


async def test_approve_rule_requires_an_existing_rule_and_copies_basis(
    sessions: async_sessionmaker[AsyncSession], world: dict[str, uuid.UUID]
) -> None:
    async with sessions() as s:
        with pytest.raises(LookupError):
            await rules_memory.approve_rule(
                s, uuid.uuid4(), world["user"], run_id=None, approved_at=NOW
            )
        rule_id = await add_rule(s, world, ["h1"])
        approval = await rules_memory.approve_rule(
            s, rule_id, world["user"], run_id=None, approved_at=NOW
        )
    assert approval.scope == "long_term"
    assert approval.basis_clause_hashes == ["h1"]
    assert approval.approved_by == world["user"]


async def test_prior_feedback_lists_reject_and_revise_reasons_of_the_slot(
    sessions: async_sessionmaker[AsyncSession], world: dict[str, uuid.UUID]
) -> None:
    async with sessions() as s:
        rule_id = await add_rule(s, world, ["h1"])
        other_rule = await add_rule(s, world, ["h2"], slot="other_slot")
        for target, action, reason in (
            (rule_id, "reject", "기준값이 틀렸다"),
            (rule_id, "approve", "승인은 제외"),
            (other_rule, "reject", "다른 자리"),
        ):
            request = ReviewRequest(
                run_id=world["run"],
                input_set_id=uuid.uuid4(),
                kind="rule",
                target_id=target,
                why="x",
                status="decided",
            )
            s.add(request)
            await s.flush()
            s.add(
                ReviewDecision(
                    request_id=request.id,
                    run_id=world["run"],
                    reviewer_id=world["user"],
                    action=action,
                    reason=reason,
                )
            )
        await s.flush()
        got = await rules_memory.prior_feedback(s, world["project"], SLOT)
    assert [(f.action, f.reason) for f in got] == [("reject", "기준값이 틀렸다")]
    assert got[0].rule_version_id == rule_id
