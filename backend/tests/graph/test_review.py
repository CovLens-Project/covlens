"""D-07: `review_gate` and `human_review` (03 §2.2, §2.3, D-32).

Real nodes: intake (no documents), review_gate, human_review. The prep branches are empty;
`resolve_rules` and `compare` are stand-ins that write the rows the review reads (a rule per
slot, one finding per item) and rewrite the finding rows on every pass the way the real
`compare` does. The real `resolve_rules` is used in the test that checks a revised rule.
"""

import datetime as dt
import uuid
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy import Engine, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.db.models import (
    Approval,
    AuditEvent,
    CellMapping,
    ChecklistItem,
    Finding,
    ReviewDecision,
    ReviewRequest,
    RuleVersion,
)
from covlens.domain.types import DecisionAction, ResumeRoute, ReviewRequestKind
from covlens.graph.deps import get_sessions
from covlens.graph.nodes import NODES, NodeFn
from covlens.graph.review_apply import InvalidDecision, apply_decisions
from covlens.graph.review_core import (
    ReviewFacts,
    ReviewReason,
    interpretation_index,
    needs_review,
    route_for,
)
from covlens.graph.review_store import ensure_checklist, ensure_requests
from covlens.graph.state import ResumePayload, RunState
from covlens.tools import rules_memory
from graph.conftest import RunnerFactory

Sessions = async_sessionmaker[AsyncSession]

ALL_QUIET = ReviewFacts(
    unapproved_rules=0,
    proposed_mappings=0,
    non_normal_findings=0,
    human_check_findings=0,
    auto_publish=True,
)


# --- pure: the four conditions and the route priority ----------------------------------------


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"unapproved_rules": 1}, ReviewReason.PENDING_APPROVAL),
        ({"proposed_mappings": 1}, ReviewReason.PENDING_APPROVAL),
        ({"pending_missing_types": 1}, ReviewReason.PENDING_APPROVAL),
        ({"non_normal_findings": 1}, ReviewReason.NON_NORMAL_VERDICT),
        ({"human_check_findings": 1}, ReviewReason.HUMAN_CHECK),
        ({"auto_publish": False}, ReviewReason.AUTO_PUBLISH_OFF),
    ],
)
def test_each_condition_alone_needs_review(change: dict[str, Any], reason: ReviewReason) -> None:
    needed, reasons = needs_review(ALL_QUIET.model_copy(update=change))
    assert needed is True and reasons == [reason]


def test_nothing_hit_needs_no_review() -> None:
    assert needs_review(ALL_QUIET) == (False, [])


def test_reasons_list_every_hit_condition() -> None:
    facts = ALL_QUIET.model_copy(
        update={"unapproved_rules": 2, "non_normal_findings": 1, "auto_publish": False}
    )
    assert needs_review(facts)[1] == [
        ReviewReason.PENDING_APPROVAL,
        ReviewReason.NON_NORMAL_VERDICT,
        ReviewReason.AUTO_PUBLISH_OFF,
    ]


A, R, J, S, X = (
    DecisionAction.APPROVE,
    DecisionAction.REVISE,
    DecisionAction.REJECT,
    DecisionAction.SUPPLEMENT,
    DecisionAction.REJECT_RUN,
)
K = ReviewRequestKind


@pytest.mark.parametrize(
    ("decisions", "route"),
    [
        ([(A, K.RULE), (A, K.MAPPING)], ResumeRoute.APPROVE),
        ([(A, K.RULE), (J, K.RULE)], ResumeRoute.REVISE_RULES),  # items using it recalculate
        ([(J, K.INTERPRETATION)], ResumeRoute.REVISE_RULES),
        ([(A, K.RULE), (R, K.RULE)], ResumeRoute.REVISE_RULES),
        ([(A, K.INTERPRETATION)], ResumeRoute.REVISE_RULES),
        ([(J, K.MAPPING)], ResumeRoute.REVISE_RULES),  # items using its value are recalculated
        ([(A, K.MAPPING)], ResumeRoute.APPROVE),  # same value already used: only the flag goes
        ([(A, K.MISSING_TYPE)], ResumeRoute.APPROVE),
        ([(A, K.VERSION_CONFLICT)], ResumeRoute.SUPPLEMENT),
        ([(R, K.RULE), (S, None)], ResumeRoute.SUPPLEMENT),
        ([(R, K.RULE), (S, None), (X, None)], ResumeRoute.REJECT_RUN),
        ([], ResumeRoute.APPROVE),
    ],
)
def test_route_priority(decisions: list[Any], route: ResumeRoute) -> None:
    assert route_for(decisions) == route


def test_interpretation_choice_accepts_labels_and_option_values() -> None:
    assert [interpretation_index(c, 2) for c in ("A", "b", "0", "1")] == [0, 1, 0, 1]
    for bad in ("C", "2", "", "x1"):
        with pytest.raises(ValueError):
            interpretation_index(bad, 2)


# --- stand-in nodes and seeding ---------------------------------------------------------------


@dataclass
class Item:
    key: str
    slot: str
    verdict: str = "normal"
    flags: tuple[str, ...] = ()


class Case:
    """A fresh project and run of its own: the shared fixture project is left alone."""

    def __init__(self, engine: Engine, *, auto_publish: bool = False) -> None:
        tag = uuid.uuid4().hex[:8]
        self.engine = engine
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
                    "INSERT INTO projects (code, name, language, config_key, auto_publish) "
                    "VALUES (:c, 'MOCK_p', 'en', 'vl', :a) RETURNING id"
                ),
                {"c": f"RV{tag}", "a": auto_publish},
            ).scalar_one()
            start = dt.date(2000, 1, 1) + dt.timedelta(days=uuid.uuid4().int % 100_000)
            self.run_id: uuid.UUID = conn.execute(
                text(
                    "INSERT INTO runs (project_id, run_no, period_start, period_end, tz, "
                    "reference_date, status, missing, requested_by) VALUES "
                    "(:p, :n, :s, :e, 'UTC', '2025-12-31', 'queued', '{}', :u) RETURNING id"
                ),
                {"p": self.project, "n": f"R-{tag}", "s": start,
                 "e": start + dt.timedelta(days=89), "u": self.user},
            ).scalar_one()  # fmt: skip

    def nodes(self, rules: dict[str, str], items: list[Item], calls: list[str]) -> dict[str, Any]:
        """`rules`: slot -> status of the rule the stand-in writes when the slot has none."""

        async def resolve(state: RunState) -> dict[str, Any]:
            calls.append("resolve_rules")
            run_id, input_set = uuid.UUID(state["run_id"]), uuid.UUID(state["input_set_id"])
            async with get_sessions()() as s, s.begin():
                newest = {
                    r.slot_key: r
                    for r in await s.scalars(
                        select(RuleVersion)
                        .where(RuleVersion.run_id == run_id, RuleVersion.input_set_id == input_set)
                        .order_by(RuleVersion.created_at)
                    )
                }
                for slot, status in rules.items():
                    if slot in newest:
                        continue
                    rule = RuleVersion(
                        project_id=self.project, slot_key=slot, run_id=run_id,
                        input_set_id=input_set, metric="availability_pct", comparator=">=",
                        threshold={"value": "93.4", "unit": "%"}, formula_id="vl.availability",
                        input_refs=[], evidence_ids=[], basis_clause_hashes=[f"hash-{slot}"],
                        quote="q", status=status, author="llm:x",
                        interpretations=READINGS if status == "needs_human" else None,
                    )  # fmt: skip
                    s.add(rule)
                    await s.flush()
                    newest[slot] = rule
                    if status == "needs_human":  # what resolve_rules writes for a reading
                        s.add(
                            ReviewRequest(
                                run_id=run_id,
                                input_set_id=input_set,
                                kind="interpretation",
                                target_id=rule.id, why="ambiguous", status="pending",
                                options=[
                                    {"value": "0", "label": "A"},
                                    {"value": "1", "label": "B"},
                                ],
                            )
                        )  # fmt: skip
            return {"rule_version_ids": [str(newest[slot].id) for slot in rules]}

        async def compare(state: RunState) -> dict[str, Any]:
            calls.append("compare")
            run_id, input_set = uuid.UUID(state["run_id"]), uuid.UUID(state["input_set_id"])
            async with get_sessions()() as s, s.begin():
                rule_of = {
                    r.slot_key: r.id
                    for r in await s.scalars(
                        select(RuleVersion).where(
                            RuleVersion.id.in_([uuid.UUID(i) for i in state["rule_version_ids"]])
                        )
                    )
                }
                have = {
                    f.item_key: f
                    for f in await s.scalars(
                        select(Finding).where(
                            Finding.run_id == run_id, Finding.input_set_id == input_set
                        )
                    )
                }
                ids = []
                for item in items:  # rewritten from the rule, as the real compare does
                    row = have.get(item.key) or Finding(
                        run_id=run_id, input_set_id=input_set, item_key=item.key,
                        stage=2, evidence=[], overridden_by_review=False,
                    )  # fmt: skip
                    row.rule_version_id = rule_of[item.slot]
                    row.verdict, row.flags, row.reason_codes = item.verdict, list(item.flags), []
                    s.add(row)
                    await s.flush()
                    ids.append(str(row.id))
            return {"finding_ids": ids, "needs_explain": False}

        return {"resolve_rules": resolve, "compare": compare}


READINGS = [
    {
        "label": "A", "description": "정전 포함", "metric": "availability_pct",
        "comparator": ">=", "threshold": {"value": "93.4", "unit": "%"}, "deductions": [],
        "formula_id": None, "evidence_ids": [f"clause:{uuid.uuid4()}:SC4"],
    },
    {
        "label": "B", "description": "정전 제외", "metric": "availability_pct",
        "comparator": ">=", "threshold": {"value": "95", "unit": "%"}, "deductions": [],
        "formula_id": "vl.availability", "evidence_ids": [f"clause:{uuid.uuid4()}:SC4"],
    },
]  # fmt: skip


@pytest.fixture
def case(migrated_engine: Engine) -> Case:
    return Case(migrated_engine)


def counting(name: str, calls: list[str], fn: NodeFn) -> NodeFn:
    async def node(state: RunState) -> dict[str, Any]:
        calls.append(name)
        return await fn(state)

    return node


async def decide(
    sessions: Sessions,
    case: Case,
    action: DecisionAction,
    request_id: uuid.UUID | None = None,
    payload: dict[str, Any] | None = None,
    reason: str = "checked against the licence",
) -> uuid.UUID:
    async with sessions() as s, s.begin():
        row = ReviewDecision(
            request_id=request_id, run_id=case.run_id, reviewer_id=case.user,
            action=action.value, reason=reason, payload=payload,
        )  # fmt: skip
        s.add(row)
        await s.flush()
        return row.id


def payload_for(case: Case, route: str, ids: list[uuid.UUID]) -> ResumePayload:
    return ResumePayload(route=route, decision_ids=ids, reviewer_id=case.user)  # type: ignore[arg-type]


async def requests_of(sessions: Sessions, case: Case) -> list[ReviewRequest]:
    async with sessions() as s:
        rows = await s.scalars(
            select(ReviewRequest)
            .where(ReviewRequest.run_id == case.run_id)
            .order_by(ReviewRequest.created_at)
        )
        return list(rows)


async def run_status(sessions: Sessions, case: Case) -> tuple[str, str | None]:
    async with sessions() as s:
        row = (
            await s.execute(
                text("SELECT status, current_node FROM runs WHERE id = :r"), {"r": case.run_id}
            )
        ).one()
        return row[0], row[1]


async def events(sessions: Sessions, case: Case, name: str) -> list[AuditEvent]:
    async with sessions() as s:
        return list(
            await s.scalars(
                select(AuditEvent).where(AuditEvent.run_id == case.run_id, AuditEvent.event == name)
            )
        )


async def findings_by_key(sessions: Sessions, case: Case) -> dict[str, Finding]:
    async with sessions() as s:
        rows = await s.scalars(select(Finding).where(Finding.run_id == case.run_id))
        return {f.item_key: f for f in rows}


# --- the gate: each condition, and the path with none -----------------------------------------


@pytest.mark.parametrize(
    ("auto_publish", "item", "needs_review_now"),
    [
        (True, Item("a", "s1"), False),
        (False, Item("a", "s1"), True),  # condition 4: auto publish off
        (True, Item("a", "s1", verdict="caution"), True),  # condition 2: not normal
        (True, Item("a", "s1", flags=("human_check",)), True),  # condition 3: human check
    ],
)
async def test_gate_sends_to_review_or_straight_to_draft(
    migrated_engine: Engine,
    new_runner: RunnerFactory,
    sessions: Sessions,
    auto_publish: bool,
    item: Item,
    needs_review_now: bool,
) -> None:
    case = Case(migrated_engine, auto_publish=auto_publish)
    calls: list[str] = []
    overrides = case.nodes({"s1": "reused"}, [item], calls)
    async with new_runner(node_overrides=overrides) as runner:
        await runner.start_run(case.run_id)
        paused = await runner.paused_node(case.run_id)
    if needs_review_now:
        assert paused == "human_review"
        assert await run_status(sessions, case) == ("waiting_review", "human_review")
    else:
        assert paused is None  # drafted and published without a stop (auto publish, AC-10)
        assert (await run_status(sessions, case))[0] == "published"


async def test_gate_condition_one_new_rule_needs_review_even_when_everything_is_normal(
    migrated_engine: Engine, new_runner: RunnerFactory, sessions: Sessions
) -> None:
    case = Case(migrated_engine, auto_publish=True)
    overrides = case.nodes({"s1": "pending_approval"}, [Item("a", "s1")], [])
    async with new_runner(node_overrides=overrides) as runner:
        await runner.start_run(case.run_id)
        assert await runner.paused_node(case.run_id) == "human_review"
        assert (await runner.state_values(case.run_id))["review"]["reasons"] == ["pending_approval"]


# --- the five paths -------------------------------------------------------------------------


async def start_with_pending_rule(
    case: Case, runner: Any, calls: list[str], sessions: Sessions
) -> ReviewRequest:
    await runner.start_run(case.run_id)
    assert await runner.paused_node(case.run_id) == "human_review"
    rule_requests = [r for r in await requests_of(sessions, case) if r.kind == "rule"]
    assert len(rule_requests) == 1
    return rule_requests[0]


def pending_case(case: Case, calls: list[str]) -> dict[str, Any]:
    return case.nodes(
        {"s1": "pending_approval"},
        [Item("a", "s1", verdict="caution", flags=("pending_approval",))],
        calls,
    )


async def test_approve_writes_long_term_approval_and_goes_to_draft(
    case: Case, new_runner: RunnerFactory, sessions: Sessions
) -> None:
    calls: list[str] = []
    async with new_runner(node_overrides=pending_case(case, calls)) as runner:
        request = await start_with_pending_rule(case, runner, calls, sessions)
        did = await decide(sessions, case, A, request.id)
        await runner.resume_run(case.run_id, payload_for(case, "approve", [did]))
        assert await runner.paused_node(case.run_id) == "publish_gate"
        assert (await run_status(sessions, case))[0] == "waiting_publish"

    async with sessions() as s:
        rule = await s.scalar(select(RuleVersion).where(RuleVersion.run_id == case.run_id))
        assert rule is not None
        approvals = list(await s.scalars(select(Approval).where(Approval.target_id == rule.id)))
        assert len(approvals) == 1
        approval = approvals[0]
        assert approval.scope == "long_term" and approval.target_kind == "rule"
        assert approval.approved_by == case.user and approval.run_id == case.run_id
        assert approval.basis_clause_hashes == ["hash-s1"]  # the basis clause text hash, D-32
        assert approval.approved_at is not None
        # The next run finds the rule in long-term memory when the clause text is unchanged.
        reused = await rules_memory.get(s, case.project, "s1", ["hash-s1"])
        assert reused is not None and reused.id == rule.id
        assert await rules_memory.get(s, case.project, "s1", ["other-hash"]) is None
    assert (await requests_of(sessions, case))[0].status == "approved"
    # The row was judged while the rule was new; it is not new any more.
    assert "pending_approval" not in (await findings_by_key(sessions, case))["a"].flags
    (event,) = await events(sessions, case, "rule_approved")
    assert event.actor == f"user:{case.user}" and event.target == str(rule.id)


async def test_revise_rules_writes_human_version_and_recomputes_from_resolve_rules(
    case: Case, new_runner: RunnerFactory, sessions: Sessions
) -> None:
    calls: list[str] = []
    overrides = {**pending_case(case, calls), "intake": counting("intake", calls, NODES_INTAKE)}
    async with new_runner(node_overrides=overrides) as runner:
        request = await start_with_pending_rule(case, runner, calls, sessions)
        did = await decide(
            sessions, case, R, request.id, {"threshold": {"value": "95", "unit": "%"}}
        )
        await runner.resume_run(case.run_id, payload_for(case, "revise_rules", [did]))
        # Back at the stop: the person's own version is itself new, so a person looks again.
        assert await runner.paused_node(case.run_id) == "human_review"

    assert calls.count("resolve_rules") == 2 and calls.count("compare") == 2
    assert calls.count("intake") == 1  # same input set
    async with sessions() as s:
        rules = list(
            await s.scalars(
                select(RuleVersion)
                .where(RuleVersion.run_id == case.run_id)
                .order_by(RuleVersion.created_at)
            )
        )
        assert [r.status for r in rules] == ["pending_approval", "human_revised"]
        old, new = rules
        assert new.author == f"user:{case.user}" and new.supersedes_id == old.id
        assert new.threshold == {"value": "95", "unit": "%"} and new.metric == old.metric
        finding = (await findings_by_key(sessions, case))["a"]
        assert finding.rule_version_id == new.id  # compare ran again on the human rule
    assert [r.status for r in await requests_of(sessions, case) if r.kind == "rule"] == [
        "revised",
        "pending",
    ]
    assert (await events(sessions, case, "rule_revised"))[0].data["changed"] == ["threshold"]


async def test_supplement_waits_and_resume_goes_back_to_intake(
    case: Case, new_runner: RunnerFactory, sessions: Sessions
) -> None:
    calls: list[str] = []
    overrides = {**pending_case(case, calls), "intake": counting("intake", calls, NODES_INTAKE)}
    async with new_runner(node_overrides=overrides) as runner:
        await start_with_pending_rule(case, runner, calls, sessions)
        first = (await runner.state_values(case.run_id))["input_set_id"]
        did = await decide(sessions, case, S, None, {"requested_items": ["actuals"]})
        await runner.mark_waiting_supplement(case.run_id)  # what the API does: no resume job
        assert (await run_status(sessions, case))[0] == "waiting_supplement"
        await runner.resume_run(case.run_id, payload_for(case, "supplement", [did]))
        second = (await runner.state_values(case.run_id))["input_set_id"]
        assert await runner.paused_node(case.run_id) == "human_review"

    assert calls.count("intake") == 2 and first != second
    (event,) = await events(sessions, case, "supplement_requested")
    assert event.data["requested_items"] == ["actuals"]


async def test_confirming_the_run_without_a_request_goes_to_draft(
    migrated_engine: Engine, new_runner: RunnerFactory, sessions: Sessions
) -> None:
    """F-04: the gate stopped on a non-normal verdict, so there is no request to approve."""
    case = Case(migrated_engine, auto_publish=True)
    overrides = case.nodes({"s1": "reused"}, [Item("a", "s1", verdict="caution")], [])
    async with new_runner(node_overrides=overrides) as runner:
        await runner.start_run(case.run_id)
        assert await runner.paused_node(case.run_id) == "human_review"
        assert await requests_of(sessions, case) == []
        did = await decide(sessions, case, A, None, reason="verdict looks right")
        await runner.resume_run(case.run_id, payload_for(case, "approve", [did]))
        assert await runner.paused_node(case.run_id) == "publish_gate"
        assert (await run_status(sessions, case))[0] == "waiting_publish"
    (event,) = await events(sessions, case, "run_review_confirmed")
    assert event.actor == f"user:{case.user}" and event.target == str(case.run_id)


async def test_reject_run_ends_rejected_and_keeps_the_reason_in_audit(
    case: Case, new_runner: RunnerFactory, sessions: Sessions
) -> None:
    calls: list[str] = []
    async with new_runner(node_overrides=pending_case(case, calls)) as runner:
        await start_with_pending_rule(case, runner, calls, sessions)
        did = await decide(sessions, case, X, None, reason="wrong period")
        await runner.resume_run(case.run_id, payload_for(case, "reject_run", [did]))
        assert await runner.paused_node(case.run_id) is None

    assert (await run_status(sessions, case))[0] == "rejected"
    (event,) = await events(sessions, case, "run_rejected")
    assert event.data["reason"] == "wrong period"
    async with sessions() as s:
        assert await s.scalar(select(Approval.id).where(Approval.run_id == case.run_id)) is None


async def test_version_conflict_decision_refixes_inputs_from_intake(
    migrated_engine: Engine, new_runner: RunnerFactory, sessions: Sessions
) -> None:
    case = Case(migrated_engine)
    with migrated_engine.begin() as conn:
        doc = conn.execute(
            text(
                "INSERT INTO documents (project_id, role, title) "
                "VALUES (:p, 'license', 'MOCK_licence') RETURNING id"
            ),
            {"p": case.project},
        ).scalar_one()
        versions = [
            conn.execute(
                text(
                    "INSERT INTO document_versions (document_id, version_label, valid_from, "
                    "valid_to, language, is_mock, s3_key, sha256, size, mime) VALUES "
                    "(:d, :l, :f, '2027-01-01', 'en', true, 'k', :h, 1, 'application/pdf') "
                    "RETURNING id"
                ),
                {"d": doc, "l": label, "f": start, "h": uuid.uuid4().hex},
            ).scalar_one()
            for label, start in (("v1", "2025-01-01"), ("v2", "2025-06-01"))
        ]
    calls: list[str] = []
    overrides = case.nodes({"s1": "reused"}, [Item("a", "s1")], calls)
    async with new_runner(node_overrides=overrides) as runner:
        await runner.start_run(case.run_id)
        assert await runner.paused_node(case.run_id) == "human_review"  # conflict -> review
        (request,) = [r for r in await requests_of(sessions, case) if r.kind == "version_conflict"]
        assert request.target_id == doc
        assert {o["value"] for o in request.options} == {str(v) for v in versions}
        first = (await runner.state_values(case.run_id))["input_set_id"]

        did = await decide(sessions, case, A, request.id, {"document_version_id": str(versions[1])})
        route = route_for([(A, K.VERSION_CONFLICT)])
        assert route == ResumeRoute.SUPPLEMENT  # resumes at once, no material to wait for
        await runner.resume_run(case.run_id, payload_for(case, route.value, [did]))
        second = (await runner.state_values(case.run_id))["input_set_id"]
        assert await runner.paused_node(case.run_id) == "human_review"

    assert first != second
    async with sessions() as s:
        used = list(
            await s.scalars(
                text(
                    "SELECT document_version_id FROM run_inputs WHERE input_set_id = :i"
                ).bindparams(i=uuid.UUID(second))
            )
        )
    assert used == [versions[1]]
    # The conflict is settled, so the second pass asks nothing about it.
    conflicts = [r for r in await requests_of(sessions, case) if r.kind == "version_conflict"]
    assert [(r.input_set_id, r.status) for r in conflicts] == [(uuid.UUID(first), "approved")]
    assert (await events(sessions, case, "version_chosen"))[0].data["document_version_id"] == str(
        versions[1]
    )


NODES_INTAKE = NODES["intake"]


# --- rejection, readings, mappings ------------------------------------------------------------


def two_rules(case: Case, calls: list[str]) -> dict[str, Any]:
    return case.nodes(
        {"s1": "pending_approval", "s2": "pending_approval"},
        [
            Item("a", "s1", flags=("pending_approval",)),
            Item("b", "s2", flags=("pending_approval",)),
        ],
        calls,
    )


async def request_for_slot(sessions: Sessions, case: Case, slot: str) -> ReviewRequest:
    async with sessions() as s:
        rule = await s.scalar(
            select(RuleVersion).where(
                RuleVersion.run_id == case.run_id, RuleVersion.slot_key == slot
            )
        )
        assert rule is not None
        request = await s.scalar(select(ReviewRequest).where(ReviewRequest.target_id == rule.id))
        assert request is not None
        return request


async def test_rejected_rule_makes_its_item_undeterminable_and_leaves_the_rest(
    case: Case, new_runner: RunnerFactory, sessions: Sessions
) -> None:
    async with new_runner(node_overrides=two_rules(case, [])) as runner:
        await runner.start_run(case.run_id)
        bad = await request_for_slot(sessions, case, "s1")
        good = await request_for_slot(sessions, case, "s2")
        ids = [
            await decide(sessions, case, J, bad.id, reason="clause does not say that"),
            await decide(sessions, case, A, good.id),
        ]
        route = route_for([(J, K.RULE), (A, K.RULE)])
        await runner.resume_run(case.run_id, payload_for(case, route.value, ids))
        # D-07: a rejection recalculates, so the gate looks at the rows again and stops again
        # for the undeterminable one; nothing is left to decide on a rule.
        assert await runner.paused_node(case.run_id) == "human_review"
        assert [r.status for r in await requests_of(sessions, case)] == ["rejected", "approved"]

    rows = await findings_by_key(sessions, case)
    assert rows["a"].verdict == "undeterminable" and rows["a"].overridden_by_review is True
    assert rows["a"].reason_codes == ["RULE_REJECTED"]
    assert rows["a"].flags == []
    assert rows["b"].verdict == "normal" and rows["b"].overridden_by_review is False
    assert rows["b"].flags == []  # approved, no longer new
    assert (await request_for_slot(sessions, case, "s1")).status == "rejected"
    assert len(await events(sessions, case, "rule_rejected")) == 1
    async with sessions() as s:  # the rule row says it too (D-39 (3))
        statuses = dict((await s.execute(select(RuleVersion.slot_key, RuleVersion.status).where(
            RuleVersion.run_id == case.run_id))).all())  # fmt: skip
    assert statuses["s1"] == "rejected" and statuses["s2"] != "rejected"
    async with sessions() as s:  # only the good rule reached long-term memory
        approved = list(await s.scalars(select(Approval.target_id)))
        good_rule = await s.scalar(
            select(RuleVersion.id).where(
                RuleVersion.run_id == case.run_id, RuleVersion.slot_key == "s2"
            )
        )
        assert good_rule in approved
        bad_rule = await s.scalar(select(RuleVersion.id).where(
            RuleVersion.run_id == case.run_id, RuleVersion.slot_key == "s1"))  # fmt: skip
        assert bad_rule not in approved


async def test_rejection_survives_a_revise_that_recomputes_every_row(
    case: Case, new_runner: RunnerFactory, sessions: Sessions
) -> None:
    calls: list[str] = []
    async with new_runner(node_overrides=two_rules(case, calls)) as runner:
        await runner.start_run(case.run_id)
        bad = await request_for_slot(sessions, case, "s1")
        other = await request_for_slot(sessions, case, "s2")
        ids = [
            await decide(sessions, case, J, bad.id),
            await decide(sessions, case, R, other.id, {"comparator": ">"}),
        ]
        await runner.resume_run(case.run_id, payload_for(case, "revise_rules", ids))
        assert await runner.paused_node(case.run_id) == "human_review"

    assert calls.count("compare") == 2  # compare rewrote every row from the stored rules
    rows = await findings_by_key(sessions, case)
    assert rows["a"].verdict == "undeterminable" and rows["a"].overridden_by_review is True
    # The rejected rule is not asked about again; the revised one is.
    pending = [r for r in await requests_of(sessions, case) if r.status == "pending"]
    assert len(pending) == 1 and pending[0].impact["slot_key"] == "s2"


async def test_chosen_reading_becomes_a_human_rule_with_a_long_term_approval(
    case: Case, new_runner: RunnerFactory, sessions: Sessions
) -> None:
    overrides = case.nodes({"s1": "needs_human"}, [Item("a", "s1")], [])
    async with new_runner(node_overrides=overrides) as runner:
        await runner.start_run(case.run_id)
        requests = await requests_of(sessions, case)
        # resolve_rules already asked about the readings: the review does not ask a second time.
        assert [r.kind for r in requests] == ["interpretation"]
        did = await decide(sessions, case, A, requests[0].id, {"interpretation": "B"})
        await runner.resume_run(case.run_id, payload_for(case, "revise_rules", [did]))

    async with sessions() as s:
        base, chosen = list(
            await s.scalars(
                select(RuleVersion)
                .where(RuleVersion.run_id == case.run_id)
                .order_by(RuleVersion.created_at)
            )
        )
        assert chosen.supersedes_id == base.id and chosen.status == "human_revised"
        assert chosen.author == f"user:{case.user}"
        assert chosen.threshold == {"value": "95", "unit": "%"}  # reading B
        approval = await s.scalar(select(Approval).where(Approval.target_id == chosen.id))
        assert approval is not None and approval.scope == "long_term"
    assert (await requests_of(sessions, case))[0].status == "approved"
    assert len(await events(sessions, case, "interpretation_chosen")) == 1


async def test_unusable_decisions_are_refused_not_ignored(
    case: Case, new_runner: RunnerFactory, sessions: Sessions
) -> None:
    async with new_runner(node_overrides=pending_case(case, [])) as runner:
        request = await start_with_pending_rule(case, runner, [], sessions)
    now = dt.datetime.now(dt.UTC)
    cases: list[tuple[DecisionAction, dict[str, Any] | None]] = [
        (R, None),  # revise with nothing to change
        (R, {"nonsense": 1}),  # not a rule field
    ]
    for action, body in cases:
        did = await decide(sessions, case, action, request.id, body)
        with pytest.raises(InvalidDecision):
            async with sessions() as s, s.begin():
                await apply_decisions(
                    s, run_id=case.run_id, input_set_id=request.input_set_id,
                    decision_ids=[did], now=now,
                )  # fmt: skip
    ghost = uuid.uuid4()
    with pytest.raises(LookupError):
        async with sessions() as s, s.begin():
            await apply_decisions(
                s, run_id=case.run_id, input_set_id=request.input_set_id,
                decision_ids=[ghost], now=now,
            )  # fmt: skip
    async with sessions() as s:  # nothing was written by the refused ones
        assert await s.scalar(select(Approval.id).where(Approval.run_id == case.run_id)) is None
        rules = list(await s.scalars(select(RuleVersion).where(RuleVersion.run_id == case.run_id)))
        assert len(rules) == 1


async def seed_mapping(
    case: Case, input_set: uuid.UUID, metric: str = "availability_pct"
) -> uuid.UUID:
    with case.engine.begin() as conn:
        doc = conn.execute(
            text(
                "INSERT INTO documents (project_id, role, title) "
                "VALUES (:p, 'model', 'MOCK_m') RETURNING id"
            ),
            {"p": case.project},
        ).scalar_one()
        version = conn.execute(
            text(
                "INSERT INTO document_versions (document_id, version_label, language, is_mock, "
                "s3_key, sha256, size, mime) VALUES (:d, 'v1', 'en', true, 'k', :h, 1, 'x') "
                "RETURNING id"
            ),
            {"d": doc, "h": uuid.uuid4().hex},
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO run_inputs (run_id, input_set_id, role, document_version_id, "
                "sha256, s3_key) VALUES (:r, :i, 'model', :v, 'h', 'k')"
            ),
            {"r": case.run_id, "i": input_set, "v": version},
        )
        cell = conn.execute(
            text(
                "INSERT INTO model_cells (document_version_id, sheet, cell) "
                "VALUES (:v, 'S', 'B2') RETURNING id"
            ),
            {"v": version},
        ).scalar_one()
        return conn.execute(  # type: ignore[no-any-return]
            text(
                "INSERT INTO cell_mappings (project_id, metric, model_cell_id, status) "
                "VALUES (:p, :m, :c, 'proposed') RETURNING id"
            ),
            {"p": case.project, "m": metric, "c": cell},
        ).scalar_one()


async def ask(sessions: Sessions, case: Case, input_set: uuid.UUID) -> list[uuid.UUID]:
    async with sessions() as s, s.begin():
        return await ensure_requests(
            s, run_id=case.run_id, input_set_id=input_set, project_id=case.project,
            reference_date=dt.date(2025, 12, 31), rule_ids=[],
        )  # fmt: skip


async def test_proposed_mapping_is_asked_once_and_approval_goes_to_long_term(
    case: Case, sessions: Sessions
) -> None:
    input_set = uuid.uuid4()
    mapping_id = await seed_mapping(case, input_set)
    first, again = await ask(sessions, case, input_set), await ask(sessions, case, input_set)
    assert first == again and len(first) == 1  # idempotent
    (request,) = await requests_of(sessions, case)
    assert request.kind == "mapping" and request.target_id == mapping_id

    did = await decide(sessions, case, A, request.id)
    now = dt.datetime.now(dt.UTC)
    for _ in range(2):  # a repeated apply adds nothing
        async with sessions() as s, s.begin():
            await apply_decisions(
                s, run_id=case.run_id, input_set_id=input_set, decision_ids=[did], now=now
            )
    async with sessions() as s:
        mapping = await s.get(CellMapping, mapping_id)
        assert mapping is not None and mapping.status == "approved"
        approvals = list(await s.scalars(select(Approval).where(Approval.target_id == mapping_id)))
        assert [(a.target_kind, a.scope) for a in approvals] == [("mapping", "long_term")]
    assert len(await events(sessions, case, "mapping_approved")) == 1
    assert await ask(sessions, case, input_set) == []  # approved: nothing pending any more


async def test_rejected_mapping_is_not_asked_again(case: Case, sessions: Sessions) -> None:
    input_set = uuid.uuid4()
    await seed_mapping(case, input_set)
    (request_id,) = await ask(sessions, case, input_set)
    did = await decide(sessions, case, J, request_id)
    async with sessions() as s, s.begin():
        await apply_decisions(
            s, run_id=case.run_id, input_set_id=input_set, decision_ids=[did],
            now=dt.datetime.now(dt.UTC),
        )  # fmt: skip
    assert await ask(sessions, case, input_set) == []
    assert (await requests_of(sessions, case))[0].status == "rejected"


# --- idempotence, checklist -------------------------------------------------------------------


async def test_requests_and_checklist_are_not_duplicated_by_a_repeat(
    case: Case, new_runner: RunnerFactory, sessions: Sessions
) -> None:
    async with new_runner(node_overrides=two_rules(case, [])) as runner:
        await runner.start_run(case.run_id)
        input_set = uuid.UUID((await runner.state_values(case.run_id))["input_set_id"])
        before = [r.id for r in await requests_of(sessions, case)]
        assert len(before) == 2  # one rule request per new rule

    # The node body runs again on a resume or a retry: the same calls, the same result.
    assert sorted(await ask(sessions, case, input_set)) == sorted(before)
    async with sessions() as s, s.begin():
        again = await ensure_requests(
            s, run_id=case.run_id, input_set_id=input_set, project_id=case.project,
            reference_date=dt.date(2025, 12, 31),
            rule_ids=list(
                await s.scalars(select(RuleVersion.id).where(RuleVersion.run_id == case.run_id))
            ),
        )  # fmt: skip
        assert sorted(again) == sorted(before)
        assert await ensure_checklist(s, run_id=case.run_id, input_set_id=input_set) == 2
    async with sessions() as s:
        items = list(
            await s.scalars(select(ChecklistItem).where(ChecklistItem.run_id == case.run_id))
        )
    assert len(items) == 2  # one per finding row, not per call (SR-33)
    assert {i.status for i in items} == {"unchecked"} and {i.note for i in items} == {""}
    assert {i.finding_id for i in items} == {
        f.id for f in (await findings_by_key(sessions, case)).values()
    }
    assert len(await requests_of(sessions, case)) == 2


async def test_decisions_apply_once_and_audit_once(
    case: Case, new_runner: RunnerFactory, sessions: Sessions
) -> None:
    async with new_runner(node_overrides=pending_case(case, [])) as runner:
        request = await start_with_pending_rule(case, runner, [], sessions)
    did = await decide(sessions, case, A, request.id)
    for _ in range(2):
        async with sessions() as s, s.begin():
            await apply_decisions(
                s, run_id=case.run_id, input_set_id=request.input_set_id,
                decision_ids=[did], now=dt.datetime.now(dt.UTC),
            )  # fmt: skip
    async with sessions() as s:
        approvals = list(await s.scalars(select(Approval).where(Approval.run_id == case.run_id)))
    assert len(approvals) == 1
    assert len(await events(sessions, case, "rule_approved")) == 1


# --- a revised rule is used by the real resolve_rules, with no model call ----------------------


async def test_real_resolve_rules_uses_the_revised_rule_without_a_model_call(
    monkeypatch: pytest.MonkeyPatch, migrated_engine: Engine, sessions: Sessions
) -> None:
    from covlens.domain.config import load_project
    from covlens.graph.deps import NodeDeps
    from covlens.graph.nodes import resolve_rules as real_resolve_rules
    from covlens.llm.calllog import InMemoryCallLog
    from covlens.llm.fake import FakeBackend
    from covlens.search.embedder import FakeEmbedder
    from graph.test_resolve_rules import (
        SLOT,
        SLOT_TYPE,
        TARGET,
        World,
        add_rule,
        call_node,
    )

    world = World(
        migrated_engine, [[("SC4", TARGET, SLOT_TYPE), ("SC5", "Notices are written.", None)]]
    )
    await world.index(sessions)
    # One slot, the one the revised rule sits in (the VL config has two on the same clause).
    config = load_project("vl")
    one = config.model_copy(update={"slots": [x for x in config.slots if x.slot_key == SLOT]})
    monkeypatch.setattr(real_resolve_rules, "load_project", lambda _key: one)
    backend = FakeBackend()
    deps = NodeDeps(embedder=FakeEmbedder(), call_log=InMemoryCallLog(), llm_backend=backend)
    async with sessions() as s, s.begin():
        base = add_rule(world, world.run_id, author="llm:x", status="pending_approval", hashes=[])
        s.add(base)
        await s.flush()
        request = ReviewRequest(
            run_id=world.run_id, input_set_id=world.input_set, kind="rule", target_id=base.id,
            why="pending_approval", status="pending",
        )  # fmt: skip
        s.add(request)
        await s.flush()
        decision = ReviewDecision(
            request_id=request.id, run_id=world.run_id, reviewer_id=world.user, action="revise",
            reason="threshold is 94", payload={"threshold": {"value": "94", "unit": "%"}},
        )  # fmt: skip
        s.add(decision)
        await s.flush()
        await apply_decisions(
            s, run_id=world.run_id, input_set_id=world.input_set, decision_ids=[decision.id],
            now=dt.datetime.now(dt.UTC),
        )  # fmt: skip

    out = await call_node(world.state(), sessions, deps)

    assert backend.requests == []
    async with sessions() as s:
        human = await s.scalar(
            select(RuleVersion).where(
                RuleVersion.run_id == world.run_id, RuleVersion.status == "human_revised"
            )
        )
    assert human is not None and human.slot_key == SLOT and human.threshold["value"] == "94"
    assert out["rule_version_ids"] == [str(human.id)]


def test_a_choice_outside_the_conflicting_versions_leaves_the_conflict_open() -> None:
    from covlens.domain.versions import VersionConflict, VersionSelection, apply_version_choices

    selection = VersionSelection(
        selected=[],
        undated=[],
        excluded=[],
        conflicts=[VersionConflict(document_key="d", role="license", version_keys=["v1", "v2"])],
    )
    assert apply_version_choices(selection, {"d": "v9"}).conflicts == selection.conflicts
    settled = apply_version_choices(selection, {"d": "v2"})
    assert settled.selected == ["v2"] and settled.conflicts == []
    assert [(e.version_key, e.reason) for e in settled.excluded] == [("v1", "superseded")]
