"""D-08: `draft`, `publish_gate`, `publish` (03 §4.8, SR-25, AC-07, AC-10).

The draft checks are tested as pure functions over a hand-built basis, then the nodes against
the test database with a fake LLM. The full-graph tests reuse the review tests' stand-in
`resolve_rules`/`compare` and add evidence and a calc record to each finding.
"""

import datetime as dt
import json
import os
import uuid
from decimal import Decimal
from typing import Any

import pytest
from langchain_core.runnables.config import var_child_runnable_config
from sqlalchemy import Engine, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.api.follow_up_view import FollowUpSnapshot
from covlens.db.models import (
    AuditEvent,
    CalcRecord,
    Explanation,
    Finding,
    FollowUp,
    Hypothesis,
    MarketSnapshot,
    Publication,
    ReportDraft,
    WatchlistProposal,
)
from covlens.domain.draft_checks import DraftSections, make_issue
from covlens.domain.types import EvidenceKind
from covlens.graph.deps import DEPS_KEY, SESSION_FACTORY_KEY, NodeDeps, get_sessions
from covlens.graph.draft_core import DraftBasis, ItemBasis, issues_of
from covlens.graph.nodes import NodeFn, draft, publish
from covlens.graph.nodes.publish_gate import DraftNotPublishable
from covlens.graph.publish_bundle import bundle_key
from covlens.graph.state import PublishRequestPayload, ResumePayload, RunState
from covlens.llm.calllog import InMemoryCallLog
from covlens.llm.errors import LlmFailed
from covlens.llm.explain import EvidenceRef, Fact, FindingSummary
from covlens.llm.fake import FakeBackend, FakeReply
from covlens.llm.schemas import DraftParagraphs, DraftSentence
from covlens.storage.s3 import S3Storage
from graph.conftest import MemoryStorage, RunnerFactory
from graph.test_review import (
    Case,
    Item,
    events,
    payload_for,
    run_status,
)

Sessions = async_sessionmaker[AsyncSession]

CLAUSE = f"clause:{uuid.UUID(int=7)}:SC4"
GOOD = "가용률은 93.4%로 기준값 93.4%와 같다."
PERIOD = (dt.date(2025, 1, 1), dt.date(2025, 3, 31))
REFERENCE = dt.date(2025, 12, 31)


# --- the checks, as pure functions -----------------------------------------------------------


def basis_with(*facts: tuple[str, str]) -> DraftBasis:
    item = ItemBasis(
        summary=FindingSummary(
            item_key="a",
            verdict="caution",
            facts=[Fact(label=label, value=value) for label, value in facts],
        ),
        refs=[EvidenceRef(evidence_id=CLAUSE, kind=EvidenceKind.CLAUSE, label="SC4")],
        hypotheses=[],
        decisions=[],
        allowed=[Decimal(value) for _, value in facts] + [REFERENCE],
        finding_id=uuid.uuid4(),
        verdict="caution",
        reason_codes=[],
        next_test_date=None,
    )
    return DraftBasis(items={"a": item}, run_dates=[REFERENCE])


def sections(*sentences: tuple[str, list[str]]) -> DraftSections:
    return DraftSections.model_validate(
        {
            "basis_hash": "h",
            "paragraphs": [
                {
                    "item_key": "a",
                    "sentences": [{"sentence": s, "evidence_ids": e} for s, e in sentences],
                }
            ],
        }
    )


def codes(found: list[Any]) -> list[tuple[str, int | None, str]]:
    return [(i.code, i.sentence, i.detail) for i in found]


def test_clean_sentence_passes() -> None:
    assert issues_of(sections((GOOD, [CLAUSE])), basis_with(("r", "93.4"))) == []


def test_sentence_without_evidence_is_marked() -> None:
    found = issues_of(sections((GOOD, [])), basis_with(("r", "93.4")))
    assert codes(found) == [("missing_evidence", 0, "")]


def test_evidence_that_is_not_in_this_run_is_marked() -> None:
    other = f"clause:{uuid.UUID(int=8)}:SC4"
    found = issues_of(sections((GOOD, [CLAUSE, other])), basis_with(("r", "93.4")))
    assert codes(found) == [("unknown_evidence", 0, other)]


def test_number_that_matches_no_calculated_value_is_marked_not_fixed() -> None:
    body = sections(("가용률은 95%이다.", [CLAUSE]))
    found = issues_of(body, basis_with(("r", "93.4")))
    assert codes(found) == [("number_mismatch", 0, "95%")]
    assert body.paragraphs[0].sentences[0].sentence == "가용률은 95%이다."  # never rewritten


def test_number_check_respects_boundaries() -> None:
    # "5" must not be accepted because it is inside "95%" (the D-04 bug), nor the reverse.
    found = issues_of(sections(("가용률은 95%이다.", [CLAUSE])), basis_with(("x", "5")))
    assert codes(found) == [("number_mismatch", 0, "95%")]
    found = issues_of(sections(("값은 5이다.", [CLAUSE])), basis_with(("x", "95")))
    assert codes(found) == [("number_mismatch", 0, "5")]


def test_ratio_may_be_written_as_percent_with_the_shown_digits() -> None:
    assert (
        issues_of(sections(("가용률은 86.71%이다.", [CLAUSE])), basis_with(("a", "0.8671"))) == []
    )
    found = issues_of(sections(("가용률은 86.8%이다.", [CLAUSE])), basis_with(("a", "0.8671")))
    assert codes(found) == [("number_mismatch", 0, "86.8%")]


def test_date_that_is_not_a_date_of_the_run_is_marked() -> None:
    assert issues_of(sections(("기준일은 2025-12-31이다.", [CLAUSE])), basis_with()) == []
    found = issues_of(sections(("기준일은 2025-11-30이다.", [CLAUSE])), basis_with())
    assert codes(found) == [("date_mismatch", 0, "2025-11-30")]


@pytest.mark.parametrize("phrase", ["위반 확정", "계약 위반이다", "계약을 위반했다", "위반확정"])
def test_forbidden_phrase_is_marked(phrase: str) -> None:
    found = issues_of(sections((f"이 건은 {phrase}.", [CLAUSE])), basis_with())
    assert [c[0] for c in codes(found)] == ["forbidden_phrase"]


def test_suspected_wording_is_allowed() -> None:
    assert issues_of(sections(("위반이 의심된다.", [CLAUSE])), basis_with()) == []


def test_empty_paragraph_is_marked_and_each_problem_has_a_message() -> None:
    body = DraftSections.model_validate(
        {"basis_hash": "h", "paragraphs": [{"item_key": "a", "sentences": []}]}
    )
    (found,) = issues_of(body, basis_with())
    assert found.code == "paragraph_empty" and found.paragraph == 0 and found.message
    assert make_issue("number_mismatch", 2, 1, "9").paragraph == 2


def test_item_ids_in_a_sentence_are_not_loose_numbers() -> None:
    # I-48 P7: the digits of "OUT-2025-02" are part of an id, not a calculated value.
    body = sections(("OUT-2025-02 정전의 공제 시간은 12.5MWh이다.", [CLAUSE]))
    assert issues_of(body, basis_with(("x", "12.5"))) == []
    body = sections(("정전 OUT-2025-03과 VL-10은 사람 확인 대상이다.", [CLAUSE]))
    assert issues_of(body, basis_with(("x", "12.5"))) == []


def test_a_wrong_number_next_to_an_item_id_is_still_marked() -> None:
    body = sections(("OUT-2025-02 정전의 공제량은 13.5MWh이다.", [CLAUSE]))
    assert codes(issues_of(body, basis_with(("x", "12.5")))) == [("number_mismatch", 0, "13.5")]


# --- nodes against the database --------------------------------------------------------------


def ok_reply(sentence: str = GOOD) -> FakeReply:
    return FakeReply(
        output=DraftParagraphs(
            paragraphs=[[DraftSentence(sentence=sentence, evidence_ids=[CLAUSE])]]
        )
    )


def bad_reply() -> FakeReply:
    return FakeReply(
        output=DraftParagraphs(
            paragraphs=[
                [
                    DraftSentence(sentence="가용률은 95%이다.", evidence_ids=[CLAUSE]),
                    DraftSentence(sentence="이 건은 계약 위반이다.", evidence_ids=[CLAUSE]),
                    DraftSentence(sentence=GOOD, evidence_ids=["clause:nope:SC9"]),
                ]
            ]
        )
    )


def drafts_asked(backend: FakeBackend) -> list[Any]:
    return [r for r in backend.requests if r.spec.name == "draft_paragraphs"]


@pytest.fixture
def backend() -> FakeBackend:
    return FakeBackend()


@pytest.fixture
def storage() -> MemoryStorage:
    return MemoryStorage()


@pytest.fixture
def deps(backend: FakeBackend, storage: MemoryStorage) -> NodeDeps:
    return NodeDeps(
        storage=storage,  # type: ignore[arg-type]
        call_log=InMemoryCallLog(),
        llm_backend=backend,
    )


async def add_evidence(sessions: Sessions, run_id: uuid.UUID, input_set: uuid.UUID) -> None:
    """What the real compare gives a finding: clause evidence and a calc record."""
    async with sessions() as s, s.begin():
        for finding in await s.scalars(
            select(Finding).where(Finding.run_id == run_id, Finding.input_set_id == input_set)
        ):
            finding.evidence = [{"kind": "clause", "evidence_id": CLAUSE, "clause_no": "SC4"}]
            finding.next_test_date = dt.date(2026, 3, 31)
            have = await s.scalar(
                select(func.count())
                .select_from(CalcRecord)
                .where(CalcRecord.finding_id == finding.id)
            )
            if not have:
                s.add(
                    CalcRecord(
                        finding_id=finding.id, formula_id="vl.availability", formula_version="1",
                        inputs=[], intermediates={},
                        result={"value": 0.934, "results": {"availability_ratio": "0.934"}},
                    )
                )  # fmt: skip


class World:
    """A project, a run and findings written directly, for tests of one node."""

    def __init__(self, engine: Engine, sessions: Sessions, items: list[Item]) -> None:
        self.case = Case(engine)
        self.sessions = sessions
        self.items = items
        self.input_set = uuid.uuid4()

    async def build(self) -> None:
        async with self.sessions() as s, s.begin():
            for item in self.items:
                s.add(
                    Finding(
                        run_id=self.case.run_id, input_set_id=self.input_set, item_key=item.key,
                        stage=2, verdict=item.verdict, flags=list(item.flags), reason_codes=[],
                        evidence=[], overridden_by_review=False,
                    )
                )  # fmt: skip
        await add_evidence(self.sessions, self.case.run_id, self.input_set)

    def state(self, **extra: Any) -> RunState:
        state: dict[str, Any] = {
            "run_id": str(self.case.run_id),
            "project_id": str(self.case.project),
            "reference_date": REFERENCE.isoformat(),
            "period": {"start": PERIOD[0].isoformat(), "end": PERIOD[1].isoformat(), "tz": "UTC"},
            "input_set_id": str(self.input_set),
            "missing": [], "prep": {}, "rule_version_ids": [], "finding_ids": [],
            "needs_explain": False, "explanation_ids": [], "review": None,
            "draft_id": None, "publication_id": None, "warnings": [],
        }  # fmt: skip
        state.update(extra)
        return state  # type: ignore[return-value]

    async def drafts(self) -> list[ReportDraft]:
        async with self.sessions() as s:
            rows = await s.scalars(
                select(ReportDraft)
                .where(ReportDraft.run_id == self.case.run_id)
                .order_by(ReportDraft.version)
            )
            return list(rows)

    async def publications(self) -> list[Publication]:
        async with self.sessions() as s:
            rows = await s.scalars(
                select(Publication).where(Publication.run_id == self.case.run_id)
            )
            return list(rows)


async def run_node(fn: NodeFn, state: RunState, sessions: Sessions, deps: NodeDeps) -> Any:
    token = var_child_runnable_config.set(
        {"configurable": {SESSION_FACTORY_KEY: sessions, DEPS_KEY: deps}}
    )
    try:
        return await fn(state)
    finally:
        var_child_runnable_config.reset(token)


@pytest.fixture
async def world(migrated_engine: Engine, sessions: Sessions) -> World:
    w = World(migrated_engine, sessions, [Item("a", "s1", verdict="caution")])
    await w.build()
    return w


async def test_clean_first_answer_is_stored_without_regeneration(
    world: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps
) -> None:
    backend.queue("draft_paragraphs", ok_reply())
    update = await run_node(draft.run, world.state(), sessions, deps)
    assert len(drafts_asked(backend)) == 1
    (row,) = await world.drafts()
    assert update["draft_id"] == str(row.id) and row.version == 1
    assert row.validation == {"passed": True, "issues": []}
    assert row.sections["paragraphs"][0]["item_key"] == "a"
    assert row.sections["paragraphs"][0]["sentences"][0]["sentence"] == GOOD


async def test_bad_answer_is_regenerated_once_with_the_problems_as_feedback(
    world: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps
) -> None:
    backend.queue("draft_paragraphs", bad_reply(), ok_reply())
    await run_node(draft.run, world.state(), sessions, deps)
    first, second = drafts_asked(backend)
    assert "prior_feedback" not in first.payload.input
    feedback = json.loads(second.payload.input)["prior_feedback"]
    assert any("number_mismatch (95%)" in line for line in feedback)
    assert any("forbidden_phrase" in line for line in feedback)
    assert any("unknown_evidence" in line for line in feedback)
    (row,) = await world.drafts()
    assert row.validation == {"passed": True, "issues": []}


async def test_problems_left_after_the_one_regeneration_are_marked_in_the_draft(
    world: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps
) -> None:
    backend.queue("draft_paragraphs", bad_reply(), bad_reply(), ok_reply())  # a third is unused
    await run_node(draft.run, world.state(), sessions, deps)
    assert len(drafts_asked(backend)) == 2  # exactly one regeneration
    (row,) = await world.drafts()
    assert row.validation["passed"] is False
    found = {(i["code"], i["sentence"]) for i in row.validation["issues"]}
    assert found == {("number_mismatch", 0), ("forbidden_phrase", 1), ("unknown_evidence", 2)}
    # Marked, never fixed: the model's number stays as it wrote it.
    assert row.sections["paragraphs"][0]["sentences"][0]["sentence"] == "가용률은 95%이다."


async def test_draft_input_has_verdict_cause_and_decision_rows_only(
    world: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps
) -> None:
    backend.queue("draft_paragraphs", ok_reply())
    await run_node(draft.run, world.state(), sessions, deps)
    (request,) = drafts_asked(backend)
    body = json.loads(request.payload.input)
    assert set(body) == {"finding", "hypotheses", "decisions"}
    assert body["finding"]["verdict"] == "주의"
    names = {f["name"] for f in body["finding"]["facts"]}
    assert "가용률(비율)" in names
    # I-49 (3): no code or key reaches the model as something it could copy into a sentence.
    assert "caution" not in request.payload.input
    assert "vl.availability" not in request.payload.input
    assert "availability_ratio" not in request.payload.input
    assert CLAUSE in request.payload.fixed_context  # ids and labels, not clause text


def code_reply() -> FakeReply:
    sentence = "판정은 caution이고 사유는 RULE_REJECTED이며 vl.margin_to_min의 delay_days를 본다."
    return ok_reply(sentence)


async def test_a_sentence_with_codes_is_regenerated_once_then_marked(
    world: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps
) -> None:
    backend.queue("draft_paragraphs", code_reply(), ok_reply())
    await run_node(draft.run, world.state(), sessions, deps)
    _, second = drafts_asked(backend)
    feedback = json.loads(second.payload.input)["prior_feedback"]
    assert any("code_token (caution)" in line for line in feedback)
    (row,) = await world.drafts()
    assert row.validation == {"passed": True, "issues": []}


async def test_codes_left_after_the_regeneration_are_marked_for_the_person(
    world: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps
) -> None:
    backend.queue("draft_paragraphs", code_reply(), code_reply())
    await run_node(draft.run, world.state(), sessions, deps)
    assert len(drafts_asked(backend)) == 2
    (row,) = await world.drafts()
    assert row.validation["passed"] is False
    details = {i["detail"] for i in row.validation["issues"] if i["code"] == "code_token"}
    assert details == {"caution", "RULE_REJECTED", "vl.margin_to_min", "delay_days"}


async def test_a_model_failure_leaves_a_marked_empty_paragraph(
    world: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps
) -> None:
    backend.queue("draft_paragraphs", FakeReply(error=LlmFailed("down")))
    update = await run_node(draft.run, world.state(), sessions, deps)
    (row,) = await world.drafts()
    assert [i["code"] for i in row.validation["issues"]] == ["paragraph_empty"]
    assert update["warnings"][0]["code"] == "llm_failed"


async def test_reentry_reuses_an_unedited_draft_and_makes_no_new_version(
    world: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps
) -> None:
    backend.queue("draft_paragraphs", ok_reply())
    first = await run_node(draft.run, world.state(), sessions, deps)
    second = await run_node(draft.run, world.state(), sessions, deps)
    assert first["draft_id"] == second["draft_id"]
    assert len(await world.drafts()) == 1 and len(drafts_asked(backend)) == 1


async def test_reentry_never_overwrites_an_edited_draft(
    world: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps
) -> None:
    backend.queue("draft_paragraphs", ok_reply())
    first = await run_node(draft.run, world.state(), sessions, deps)
    edited = "검토자가 고친 문장이다. 기준값은 93.4%이다."
    async with sessions() as s, s.begin():
        row = await s.get(ReportDraft, uuid.UUID(first["draft_id"]))
        assert row is not None
        sections_ = dict(row.sections)
        sections_["paragraphs"] = [
            {"item_key": "a", "sentences": [{"sentence": edited, "evidence_ids": [CLAUSE]}]}
        ]
        row.sections = sections_
        row.edited_by = world.case.user
    # Even when the findings moved on after the edit, the person's text stays.
    async with sessions() as s, s.begin():
        finding = await s.scalar(select(Finding).where(Finding.run_id == world.case.run_id))
        assert finding is not None
        finding.verdict = "suspected_breach"
    second = await run_node(draft.run, world.state(), sessions, deps)
    assert second["draft_id"] == first["draft_id"]
    assert second["warnings"][0]["code"] == "edited_draft_stale"
    (row,) = await world.drafts()
    assert row.sections["paragraphs"][0]["sentences"][0]["sentence"] == edited
    assert len(drafts_asked(backend)) == 1


async def test_unedited_draft_gets_a_new_version_when_the_findings_changed(
    world: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps
) -> None:
    backend.queue("draft_paragraphs", ok_reply(), ok_reply())
    first = await run_node(draft.run, world.state(), sessions, deps)
    async with sessions() as s, s.begin():
        finding = await s.scalar(select(Finding).where(Finding.run_id == world.case.run_id))
        assert finding is not None
        finding.verdict = "suspected_breach"
    second = await run_node(draft.run, world.state(), sessions, deps)
    assert second["draft_id"] != first["draft_id"]
    assert [d.version for d in await world.drafts()] == [1, 2]


async def test_watchlist_proposal_is_written_from_the_finding_not_the_model(
    world: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps
) -> None:
    backend.queue("draft_paragraphs", ok_reply())
    await run_node(draft.run, world.state(), sessions, deps)
    async with sessions() as s:
        (proposal,) = await s.scalars(
            select(WatchlistProposal).where(WatchlistProposal.run_id == world.case.run_id)
        )
    assert proposal.reason == "caution" and proposal.recheck_date == dt.date(2026, 3, 31)


async def test_a_finding_without_citable_evidence_is_left_to_the_table(
    migrated_engine: Engine, sessions: Sessions, backend: FakeBackend, deps: NodeDeps
) -> None:
    w = World(migrated_engine, sessions, [Item("a", "s1")])
    async with sessions() as s, s.begin():
        s.add(
            Finding(run_id=w.case.run_id, input_set_id=w.input_set, item_key="a", stage=2,
                    verdict="normal", flags=[], reason_codes=[], evidence=[],
                    overridden_by_review=False)
        )  # fmt: skip
    await run_node(draft.run, w.state(), sessions, deps)
    assert drafts_asked(backend) == []
    (row,) = await w.drafts()
    assert row.sections["paragraphs"] == [] and row.validation["passed"] is True


# --- publish -----------------------------------------------------------------------------------


async def drafted(world: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps) -> str:
    backend.queue("draft_paragraphs", ok_reply())
    update = await run_node(draft.run, world.state(), sessions, deps)
    return str(update["draft_id"])


async def test_publish_writes_one_publication_and_a_versioned_bundle(
    world: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps, storage: MemoryStorage
) -> None:
    draft_id = await drafted(world, sessions, backend, deps)
    state = world.state(draft_id=draft_id, review={"needed": True, "published_by": "user-1"})
    first = await run_node(publish.run, state, sessions, deps)
    again = await run_node(publish.run, state, sessions, deps)  # a resume runs the node again
    assert first == again
    (pub,) = await world.publications()
    assert str(pub.id) == first["publication_id"] and pub.version == 1
    assert pub.published_by == "user-1" and pub.report_draft_id == uuid.UUID(draft_id)
    assert pub.s3_key == bundle_key(world.case.run_id, 1) and list(storage.objects) == [pub.s3_key]
    bundle = json.loads(storage.read_bytes(pub.s3_key))
    assert set(bundle) >= {
        "judgment_table", "cause_report", "watchlist", "questions", "audit_summary",
    }  # fmt: skip
    (row,) = bundle["judgment_table"]
    assert row["verdict"] == "caution" and row["calcs"][0]["result"]["results"] == {
        "availability_ratio": "0.934"
    }  # DB value as stored
    assert bundle["cause_report"]["paragraphs"][0]["sentences"][0]["sentence"] == GOOD
    assert bundle["watchlist"][0]["item_key"] == "a"
    assert "is_mock" not in json.dumps(bundle) and "모의" not in json.dumps(
        bundle, ensure_ascii=False
    )
    async with sessions() as s:
        events_ = list(
            await s.scalars(
                select(AuditEvent).where(
                    AuditEvent.run_id == world.case.run_id, AuditEvent.event == "published"
                )
            )
        )
    assert len(events_) == 1 and events_[0].data["version"] == 1


async def add_snapshot(
    sessions: Sessions, run_id: uuid.UUID, indicator: str, summary: dict[str, Any]
) -> None:
    async with sessions() as s, s.begin():
        s.add(
            MarketSnapshot(
                run_id=run_id, provider="elexon", indicator=indicator,
                period_start=dt.datetime(2025, 4, 1, tzinfo=dt.UTC),
                period_end=dt.datetime(2025, 7, 1, tzinfo=dt.UTC),
                s3_key=f"MOCK_{indicator}", summary=summary,
                fetched_at=dt.datetime(2025, 7, 2, tzinfo=dt.UTC),
                attribution="MOCK attribution",
            )
        )  # fmt: skip


async def test_bundle_carries_the_stored_market_summaries_as_they_are(
    world: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps, storage: MemoryStorage
) -> None:
    await add_snapshot(sessions, world.case.run_id, "SYSTEM_PRICE", {"mean": "61.2", "n": 3})
    await add_snapshot(sessions, world.case.run_id, "MID", {"mean": "55.0"})
    draft_id = await drafted(world, sessions, backend, deps)
    await run_node(publish.run, world.state(draft_id=draft_id), sessions, deps)
    (pub,) = await world.publications()
    bundle = json.loads(storage.read_bytes(pub.s3_key))
    assert [m["indicator"] for m in bundle["market"]] == ["MID", "SYSTEM_PRICE"]
    assert bundle["market"][1] == {
        "provider": "elexon", "indicator": "SYSTEM_PRICE",
        "period_start": "2025-04-01T00:00:00Z", "period_end": "2025-07-01T00:00:00Z",
        "summary": {"mean": "61.2", "n": 3}, "attribution": "MOCK attribution",
    }  # fmt: skip


async def test_bundle_market_is_empty_without_snapshots(
    world: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps, storage: MemoryStorage
) -> None:
    draft_id = await drafted(world, sessions, backend, deps)
    await run_node(publish.run, world.state(draft_id=draft_id), sessions, deps)
    (pub,) = await world.publications()
    assert json.loads(storage.read_bytes(pub.s3_key))["market"] == []


async def test_publish_without_a_reviewer_is_published_by_auto(
    world: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps
) -> None:
    draft_id = await drafted(world, sessions, backend, deps)
    await run_node(publish.run, world.state(draft_id=draft_id), sessions, deps)
    (pub,) = await world.publications()
    assert pub.published_by == "auto"


async def test_publish_refuses_a_draft_with_open_problems(
    world: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps, storage: MemoryStorage
) -> None:
    backend.queue("draft_paragraphs", bad_reply(), bad_reply())
    update = await run_node(draft.run, world.state(), sessions, deps)
    state = world.state(draft_id=update["draft_id"], review={"published_by": "u"})
    with pytest.raises(DraftNotPublishable):
        await run_node(publish.run, state, sessions, deps)
    assert await world.publications() == [] and storage.objects == {}


# --- the whole graph ---------------------------------------------------------------------------


def with_evidence(case: Case, nodes: dict[str, NodeFn], sessions: Sessions) -> dict[str, NodeFn]:
    stand_in = nodes["compare"]

    async def compare(state: RunState) -> dict[str, Any]:
        update = await stand_in(state)
        await add_evidence(
            get_sessions(), uuid.UUID(state["run_id"]), uuid.UUID(state["input_set_id"])
        )
        return update

    return {**nodes, "compare": compare}


async def publications_of(sessions: Sessions, case: Case) -> list[Publication]:
    async with sessions() as s:
        return list(await s.scalars(select(Publication).where(Publication.run_id == case.run_id)))


async def test_all_normal_with_prior_approved_rules_publishes_without_a_person(
    migrated_engine: Engine,
    new_runner: RunnerFactory,
    sessions: Sessions,
    backend: FakeBackend,
    deps: NodeDeps,
    storage: MemoryStorage,
) -> None:
    # The fixed case "all normal, rules approved before" (golden: mock_variant_case2_all_normal).
    case = Case(migrated_engine, auto_publish=True)
    nodes = with_evidence(case, case.nodes({"s1": "reused"}, [Item("a", "s1")], []), sessions)
    backend.queue("draft_paragraphs", ok_reply())
    async with new_runner(node_overrides=nodes, deps=deps) as runner:
        await runner.start_run(case.run_id)
        assert await runner.paused_node(case.run_id) is None
    assert (await run_status(sessions, case))[0] == "published"
    (pub,) = await publications_of(sessions, case)
    assert pub.published_by == "auto" and pub.version == 1
    assert pub.s3_key in storage.objects
    assert await events(sessions, case, "auto_publish_blocked") == []


async def test_auto_publish_with_a_problem_in_the_draft_waits_for_a_person(
    migrated_engine: Engine,
    new_runner: RunnerFactory,
    sessions: Sessions,
    backend: FakeBackend,
    deps: NodeDeps,
) -> None:
    case = Case(migrated_engine, auto_publish=True)
    nodes = with_evidence(case, case.nodes({"s1": "reused"}, [Item("a", "s1")], []), sessions)
    backend.queue("draft_paragraphs", bad_reply(), bad_reply())
    async with new_runner(node_overrides=nodes, deps=deps) as runner:
        await runner.start_run(case.run_id)
        assert await runner.paused_node(case.run_id) == "publish_gate"
        assert (await run_status(sessions, case))[0] == "waiting_publish"
    assert await publications_of(sessions, case) == []
    assert len(await events(sessions, case, "auto_publish_blocked")) == 1


async def test_auto_publish_stopped_by_a_problem_is_published_by_the_person_who_resumed(
    migrated_engine: Engine,
    new_runner: RunnerFactory,
    sessions: Sessions,
    backend: FakeBackend,
    deps: NodeDeps,
) -> None:
    # 05 §2.6: a publish a person made must not be recorded as "auto" after the person fixed
    # the draft (the node body runs again on resume and finds no problem left).
    case = Case(migrated_engine, auto_publish=True)
    nodes = with_evidence(case, case.nodes({"s1": "reused"}, [Item("a", "s1")], []), sessions)
    backend.queue("draft_paragraphs", bad_reply(), bad_reply())
    async with new_runner(node_overrides=nodes, deps=deps) as runner:
        await runner.start_run(case.run_id)
        assert await runner.paused_node(case.run_id) == "publish_gate"
        await edit_sentence(sessions, case, GOOD)
        await runner.resume_run(case.run_id, payload_for(case, "publish", []))
    assert (await run_status(sessions, case))[0] == "published"
    (pub,) = await publications_of(sessions, case)
    assert pub.published_by == str(case.user)


async def test_publish_after_two_resumes_is_recorded_for_the_last_person(
    migrated_engine: Engine,
    new_runner: RunnerFactory,
    sessions: Sessions,
    backend: FakeBackend,
    deps: NodeDeps,
) -> None:
    case = Case(migrated_engine, auto_publish=True)
    nodes = with_evidence(case, case.nodes({"s1": "reused"}, [Item("a", "s1")], []), sessions)
    backend.queue("draft_paragraphs", bad_reply(), bad_reply())
    async with new_runner(node_overrides=nodes, deps=deps) as runner:
        await runner.start_run(case.run_id)
        first = ResumePayload(route="publish", decision_ids=[], reviewer_id=uuid.uuid4())
        await runner.resume_run(case.run_id, first)  # the draft still has its problem
        assert await runner.paused_node(case.run_id) == "publish_gate"
        await edit_sentence(sessions, case, GOOD)
        await runner.resume_run(case.run_id, payload_for(case, "publish", []))
    (pub,) = await publications_of(sessions, case)
    assert pub.published_by == str(case.user) != str(first.reviewer_id)
    assert len(await events(sessions, case, "published")) == 1


async def test_reviewed_run_publishes_once_as_the_reviewer_who_resumed(
    migrated_engine: Engine,
    new_runner: RunnerFactory,
    sessions: Sessions,
    backend: FakeBackend,
    deps: NodeDeps,
    storage: MemoryStorage,
) -> None:
    case = Case(migrated_engine, auto_publish=False)
    nodes = with_evidence(case, case.nodes({"s1": "reused"}, [Item("a", "s1")], []), sessions)
    backend.queue("draft_paragraphs", ok_reply())
    async with new_runner(node_overrides=nodes, deps=deps) as runner:
        await runner.start_run(case.run_id)
        assert await runner.paused_node(case.run_id) == "human_review"
        await runner.resume_run(case.run_id, payload_for(case, "approve", []))
        assert await runner.paused_node(case.run_id) == "publish_gate"
        assert await publications_of(sessions, case) == []
        await runner.resume_run(case.run_id, payload_for(case, "publish", []))
    assert (await run_status(sessions, case))[0] == "published"
    (pub,) = await publications_of(sessions, case)
    assert pub.published_by == str(case.user)
    assert len(storage.objects) == 1 and len(await events(sessions, case, "published")) == 1


async def test_edited_draft_with_a_mistake_is_not_published_until_fixed(
    migrated_engine: Engine,
    new_runner: RunnerFactory,
    sessions: Sessions,
    backend: FakeBackend,
    deps: NodeDeps,
) -> None:
    case = Case(migrated_engine, auto_publish=False)
    nodes = with_evidence(case, case.nodes({"s1": "reused"}, [Item("a", "s1")], []), sessions)
    backend.queue("draft_paragraphs", ok_reply())
    async with new_runner(node_overrides=nodes, deps=deps) as runner:
        await runner.start_run(case.run_id)
        await runner.resume_run(case.run_id, payload_for(case, "approve", []))
        # The person saves a sentence with a number the code never produced.
        await edit_sentence(sessions, case, "가용률은 99%이다.")
        await runner.resume_run(case.run_id, payload_for(case, "publish", []))
        assert await runner.paused_node(case.run_id) == "publish_gate"  # stopped again
        assert (await run_status(sessions, case))[0] == "waiting_publish"
        assert await publications_of(sessions, case) == []
        assert len(await events(sessions, case, "publish_blocked")) == 1
        await edit_sentence(sessions, case, GOOD)
        await runner.resume_run(case.run_id, payload_for(case, "publish", []))
    assert (await run_status(sessions, case))[0] == "published"
    assert len(await publications_of(sessions, case)) == 1


async def edit_sentence(sessions: Sessions, case: Case, sentence: str) -> None:
    async with sessions() as s, s.begin():
        row = (
            await s.scalars(
                select(ReportDraft)
                .where(ReportDraft.run_id == case.run_id)
                .order_by(ReportDraft.version.desc())
            )
        ).first()
        assert row is not None
        row.sections = {
            **row.sections,
            "paragraphs": [
                {"item_key": "a", "sentences": [{"sentence": sentence, "evidence_ids": [CLAUSE]}]}
            ],
        }
        row.edited_by = case.user


# --- the real object store ---------------------------------------------------------------------


async def test_bundle_is_stored_in_s3_under_its_version_key(
    world: World, sessions: Sessions, backend: FakeBackend
) -> None:
    endpoint = os.environ.get("S3_ENDPOINT_URL")
    if not endpoint:
        pytest.fail("S3_ENDPOINT_URL is not set (see tests/storage/conftest.py)")
    import boto3
    from botocore.exceptions import ClientError

    client = boto3.client("s3", endpoint_url=endpoint, region_name="us-east-1")
    try:
        client.head_bucket(Bucket="covlens-test")
    except ClientError:
        client.create_bucket(Bucket="covlens-test")
    store = S3Storage(bucket="covlens-test", endpoint_url=endpoint, region="us-east-1")
    real = NodeDeps(storage=store, call_log=InMemoryCallLog(), llm_backend=backend)
    draft_id = await drafted(world, sessions, backend, real)
    await run_node(publish.run, world.state(draft_id=draft_id), sessions, real)
    key = bundle_key(world.case.run_id, 1)
    try:
        body = json.loads(store.read_bytes(key))
        assert body["version"] == 1 and body["published_by"] == "auto"
        assert body["run_id"] == str(world.case.run_id)
    finally:
        store.delete(key)


# --- publish request: comment and follow-ups (F-05, D-42) ----------------------------------------

FULL_EVIDENCE = {
    "kind": "clause", "evidence_id": CLAUSE, "document_title": "MOCK Contract",
    "version_label": "v1", "clause_no": "SC4", "page": 3, "excerpt": "Availability 93.4%",
    "translation_status": "done",
}  # fmt: skip
REQUEST = {
    "comment": "checked with the operator",
    "follow_ups": [
        {"item": "Ask for the outage log", "owner": "Ops", "due": "2026-02-01"},
        {"item": "Recheck next quarter"},
    ],
}


async def explain_finding(sessions: Sessions, world: World) -> None:
    """Give the finding the full evidence shape the API reads, a cause and one hypothesis."""
    async with sessions() as s, s.begin():
        finding = await s.scalar(select(Finding).where(Finding.run_id == world.case.run_id))
        assert finding is not None
        finding.evidence = [FULL_EVIDENCE]
        explanation = Explanation(finding_id=finding.id, factors=[], unexplained=False)
        s.add(explanation)
        await s.flush()
        s.add(
            Hypothesis(
                explanation_id=explanation.id, text="Planned outage", check={}, outcome="supported",
                evidence=[FULL_EVIDENCE],
            )
        )  # fmt: skip


async def follow_ups_of(sessions: Sessions, world: World) -> list[FollowUp]:
    async with sessions() as s:
        rows = await s.scalars(
            select(FollowUp).where(FollowUp.run_id == world.case.run_id).order_by(FollowUp.title)
        )
        return list(rows)


def reviewed(**extra: Any) -> dict[str, Any]:
    return {"needed": True, "published_by": "user-1", "publish_request": REQUEST, **extra}


async def test_publish_creates_follow_ups_with_a_snapshot_and_keeps_the_comment(
    world: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps, storage: MemoryStorage
) -> None:
    await explain_finding(sessions, world)
    draft_id = await drafted(world, sessions, backend, deps)
    state = world.state(draft_id=draft_id, review=reviewed())
    first = await run_node(publish.run, state, sessions, deps)
    again = await run_node(publish.run, state, sessions, deps)  # a resume runs the node again
    assert first == again
    rows = await follow_ups_of(sessions, world)
    assert [(r.title, r.owner, r.due_date, r.status, r.source) for r in rows] == [
        ("Ask for the outage log", "Ops", dt.date(2026, 2, 1), "open", "manual"),
        ("Recheck next quarter", None, None, "open", "manual"),
    ]  # still two after the second run
    assert str(rows[0].publication_id) == first["publication_id"]
    snapshot = FollowUpSnapshot.model_validate(rows[0].snapshot)
    assert snapshot.review_comment == REQUEST["comment"]
    assert [(f.title, f.verdict.value) for f in snapshot.findings] == [("a", "caution")]
    assert snapshot.cause_status == "explained"
    assert [(h.text, h.outcome.value) for h in snapshot.hypotheses] == [
        ("Planned outage", "supported")
    ]
    assert [e.evidence_id for e in snapshot.evidence] == [CLAUSE]
    (pub,) = await world.publications()
    assert json.loads(storage.read_bytes(pub.s3_key))["review_comment"] == REQUEST["comment"]
    async with sessions() as s:
        event = await s.scalar(
            select(AuditEvent).where(
                AuditEvent.run_id == world.case.run_id, AuditEvent.event == "published"
            )
        )
    assert event is not None and event.data["follow_ups"] == 2
    assert "outage" not in json.dumps(event.data) and "checked" not in json.dumps(event.data)


async def test_auto_publish_makes_no_follow_ups_and_no_comment(
    world: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps, storage: MemoryStorage
) -> None:
    draft_id = await drafted(world, sessions, backend, deps)
    await run_node(publish.run, world.state(draft_id=draft_id), sessions, deps)
    assert await follow_ups_of(sessions, world) == []
    (pub,) = await world.publications()
    assert json.loads(storage.read_bytes(pub.s3_key))["review_comment"] is None


async def test_a_reviewer_without_follow_ups_still_keeps_the_comment(
    world: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps, storage: MemoryStorage
) -> None:
    draft_id = await drafted(world, sessions, backend, deps)
    review = reviewed(publish_request={"comment": "fine", "follow_ups": []})
    await run_node(publish.run, world.state(draft_id=draft_id, review=review), sessions, deps)
    assert await follow_ups_of(sessions, world) == []
    (pub,) = await world.publications()
    assert json.loads(storage.read_bytes(pub.s3_key))["review_comment"] == "fine"


def test_publish_request_is_refused_with_any_other_route() -> None:
    request = PublishRequestPayload(comment="x")
    ResumePayload(
        route="publish", decision_ids=[], reviewer_id=uuid.uuid4(), publish_request=request
    )
    for route in ("approve", "revise_rules", "supplement", "reject_run"):
        with pytest.raises(ValueError, match="publish_request"):
            ResumePayload(
                route=route, decision_ids=[], reviewer_id=uuid.uuid4(), publish_request=request
            )  # type: ignore[arg-type]


async def test_gate_hands_the_request_to_publish_and_a_new_draft_version_is_the_one_published(
    migrated_engine: Engine,
    new_runner: RunnerFactory,
    sessions: Sessions,
    backend: FakeBackend,
    deps: NodeDeps,
) -> None:
    case = Case(migrated_engine, auto_publish=False)
    nodes = with_evidence(case, case.nodes({"s1": "reused"}, [Item("a", "s1")], []), sessions)
    backend.queue("draft_paragraphs", ok_reply())
    async with new_runner(node_overrides=nodes, deps=deps) as runner:
        await runner.start_run(case.run_id)
        await runner.resume_run(case.run_id, payload_for(case, "approve", []))
        assert await runner.paused_node(case.run_id) == "publish_gate"
        # The API saves an edit as a new version; the state still names version 1.
        await add_edited_version(sessions, case, "검토자가 고친 문장이다. 기준값은 93.4%이다.")
        resume = ResumePayload(
            route="publish", decision_ids=[], reviewer_id=case.user,
            publish_request=PublishRequestPayload.model_validate(REQUEST),
        )  # fmt: skip
        await runner.resume_run(case.run_id, resume)
    (pub,) = await publications_of(sessions, case)
    assert pub.published_by == str(case.user)
    async with sessions() as s:
        newest = await s.scalar(
            select(ReportDraft)
            .where(ReportDraft.run_id == case.run_id)
            .order_by(ReportDraft.version.desc())
        )
        rows = list(await s.scalars(select(FollowUp).where(FollowUp.run_id == case.run_id)))
    assert newest is not None and newest.version == 2 and pub.report_draft_id == newest.id
    assert len(rows) == 2


async def add_edited_version(sessions: Sessions, case: Case, sentence: str) -> None:
    async with sessions() as s, s.begin():
        previous = (
            await s.scalars(
                select(ReportDraft)
                .where(ReportDraft.run_id == case.run_id)
                .order_by(ReportDraft.version.desc())
            )
        ).first()
        assert previous is not None
        s.add(
            ReportDraft(
                run_id=case.run_id, input_set_id=previous.input_set_id,
                version=previous.version + 1,
                sections={
                    **previous.sections,
                    "paragraphs": [
                        {"item_key": "a",
                         "sentences": [{"sentence": sentence, "evidence_ids": [CLAUSE]}]}
                    ],
                },
                validation={"passed": True, "issues": []}, edited_by=case.user,
            )
        )  # fmt: skip


async def test_an_answer_cut_at_max_tokens_is_asked_again_shorter(
    world: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps
) -> None:
    # I-48 P6: a cut answer must not leave the item without a paragraph.
    backend.queue("draft_paragraphs", FakeReply.max_tokens(), ok_reply())
    update = await run_node(draft.run, world.state(), sessions, deps)
    first, second = drafts_asked(backend)
    assert "prior_feedback" not in first.payload.input
    assert "cut off" in " ".join(json.loads(second.payload.input)["prior_feedback"])
    (row,) = await world.drafts()
    assert row.validation == {"passed": True, "issues": []}
    assert row.sections["paragraphs"][0]["sentences"][0]["sentence"] == GOOD
    assert not update.get("warnings")


async def test_an_answer_cut_every_time_is_marked_empty_within_the_call_cap(
    world: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps
) -> None:
    backend.queue("draft_paragraphs", *[FakeReply.max_tokens() for _ in range(5)])
    update = await run_node(draft.run, world.state(), sessions, deps)
    assert (
        len(drafts_asked(backend)) == 1 + draft.MAX_TRUNCATION_RETRIES <= draft.MAX_CALLS_PER_ITEM
    )
    (row,) = await world.drafts()
    assert [i["code"] for i in row.validation["issues"]] == ["paragraph_empty"]
    assert update["warnings"][0]["code"] == "llm_failed"


async def test_one_section_per_finding_even_when_the_model_writes_several_paragraphs(
    world: World, sessions: Sessions, backend: FakeBackend, deps: NodeDeps
) -> None:
    # I-48 P8: the code fixes the section list; the model's paragraphs map onto it.
    two = FakeReply(
        output=DraftParagraphs(
            paragraphs=[
                [DraftSentence(sentence=GOOD, evidence_ids=[CLAUSE])],
                [DraftSentence(sentence=GOOD, evidence_ids=[CLAUSE])],
            ]
        )
    )
    backend.queue("draft_paragraphs", two)
    await run_node(draft.run, world.state(), sessions, deps)
    (row,) = await world.drafts()
    keys = [p["item_key"] for p in row.sections["paragraphs"]]
    assert keys == ["a"]
    assert len(row.sections["paragraphs"][0]["sentences"]) == 2
    assert row.validation == {"passed": True, "issues": []}


def test_a_document_title_in_the_evidence_labels_is_not_a_code_token() -> None:
    title = "MOCK_PPA_Contract_ES.pdf"
    basis = basis_with()
    basis.items["a"].refs.append(
        EvidenceRef(evidence_id="doc:1", kind=EvidenceKind.DOCUMENT, label=title)
    )
    text = f"근거는 {title} 문서이고 지연은 delay_days이다."
    sections = DraftSections(
        basis_hash="h",
        paragraphs=[
            {  # type: ignore[list-item]
                "item_key": "a",
                "sentences": [{"sentence": text, "evidence_ids": [CLAUSE]}],
            }
        ],
    )
    details = [i.detail for i in issues_of(sections, basis) if i.code == "code_token"]
    assert details == ["delay_days"]
