"""F-03 (history and audit): the history feed and a run's audit come from rows."""

import datetime as dt
import uuid
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from covlens.db.models.accounts import User
from covlens.db.models.records import AuditEvent, LlmCall
from covlens.db.models.review import Publication, ReviewDecision
from covlens.db.models.rules import Approval, RuleVersion
from covlens.db.models.runs import RunInput, RunInputExclusion
from covlens.domain.types import Role

from .test_runs_read import (
    ISET,
    OLD_ISET,
    _draft,
    _finding,
    _get,
    _project,
    _rule,
    _run,
    _statements,
    _step,
    _version,
)


def _at(day: int, hour: int = 0) -> dt.datetime:
    return dt.datetime(2026, 3, day, hour, tzinfo=dt.UTC)


def _approve(db: Session, rule: RuleVersion, user: User, **over: Any) -> Approval:
    row = Approval(
        target_kind="rule", target_id=rule.id, approved_by=user.id, scope="long_term",
        run_id=rule.run_id, basis_clause_hashes=[], approved_at=over.pop("at", _at(5)), **over,
    )  # fmt: skip
    db.add(row)
    db.commit()
    return row


def _items(client: TestClient, auth: dict[str, str], query: str = "") -> Any:
    return _get(client, auth, f"/v1/history{query}").json()


def test_history_and_audit_require_a_token(client: TestClient) -> None:
    assert client.get("/v1/history").status_code == 401
    assert client.get(f"/v1/runs/{uuid.uuid4()}/audit").status_code == 401


def test_history_has_one_item_per_event_by_source(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op, rev = users[Role.OPERATOR], users[Role.REVIEWER]
    project = _project(db)
    run = _run(db, project, op, n=1)  # created 2026-01-01
    rule = _rule(db, run)
    rule.author = "llm:haiku-x"
    db.commit()
    version = _version(db, project, op, "MOCK_contract")
    draft = _draft(db, run, 1, _at(2))
    _step(db, run, "publish", 3, ended_at=_at(3))
    _step(db, run, "compare", 2, status="failed", ended_at=_at(3, 1))
    _step(db, run, "intake", 1)  # a finished ordinary node is not an event
    db.add_all(
        [
            ReviewDecision(run_id=run.id, reviewer_id=rev.id, action="approve", reason="ok",
                           created_at=_at(4)),
            Publication(run_id=run.id, version=1, report_draft_id=draft.id,
                        published_by=str(rev.id), s3_key="p", published_at=_at(6)),
            AuditEvent(run_id=run.id, actor="agent", event="tool.called", at=_at(7)),
        ]
    )  # fmt: skip
    db.commit()
    _approve(db, rule, rev, at=_at(5))
    db.add(AuditEvent(actor=str(op.id), event="project.created", target=str(project.id), at=_at(8)))
    db.commit()

    body = _items(client, auth)
    got = {(i["kind"], i["summary"]): i for i in body["items"]}
    assert body["total"] == len(body["items"]) == len(got) == 10
    assert set(got) == {
        ("run", "run.created"), ("run", "run.completed"), ("run", "run.failed"),
        ("rule", "rule.proposed"), ("rule", "rule.approved"),
        ("decision", "review.approve"), ("decision", "report.published"),
        ("decision", "tool.called"), ("data", "document.registered"), ("data", "project.created"),
    }  # fmt: skip
    created = got[("run", "run.created")]
    assert created["run_no"] == "VL-R1" and created["run_id"] == str(run.id)
    assert created["project_id"] == str(project.id) and created["actor"] == str(op.id)
    assert got[("data", "document.registered")]["run_id"] is None
    assert got[("data", "document.registered")]["project_id"] == str(project.id)
    assert got[("data", "project.created")]["project_id"] == str(project.id)
    assert got[("run", "run.completed")]["actor"] == "agent"
    assert got[("rule", "rule.proposed")]["actor"] == "agent"
    assert got[("rule", "rule.approved")]["actor"] == str(rev.id)
    assert got[("decision", "tool.called")]["actor"] == "agent"
    assert version.id  # the registered document


def test_history_is_newest_first_with_exact_total_and_paging(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op = users[Role.OPERATOR]
    project = _project(db)
    for n in range(1, 4):
        _run(db, project, op, n=n, status="published", start=dt.date(2020 + n, 4, 1))

    body = _items(client, auth)
    assert [i["run_no"] for i in body["items"]] == ["VL-R3", "VL-R2", "VL-R1"]
    assert body["total"] == 3
    page = _items(client, auth, "?limit=2&offset=1")
    assert page["total"] == 3 and [i["run_no"] for i in page["items"]] == ["VL-R2", "VL-R1"]
    assert _items(client, auth, "?limit=2&offset=3")["items"] == []
    assert _items(client, auth, "?limit=2&offset=3")["total"] == 3


def test_history_filters_by_project_and_inclusive_dates(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op = users[Role.OPERATOR]
    vl, at = _project(db, "VL"), _project(db, "AT", "at")
    _run(db, vl, op, n=1)  # 2026-01-01
    _run(db, vl, op, n=2, start=dt.date(2025, 5, 1))  # 2026-01-02
    _run(db, at, op, n=3)  # 2026-01-03

    by_project = _items(client, auth, f"?project_id={vl.id}")
    assert by_project["total"] == 2
    assert {i["project_id"] for i in by_project["items"]} == {str(vl.id)}
    window = _items(client, auth, "?from=2026-01-02&to=2026-01-02")
    assert [i["run_no"] for i in window["items"]] == ["VL-R2"] and window["total"] == 1
    assert _items(client, auth, "?from=2026-01-03")["total"] == 1
    assert _items(client, auth, "?to=2026-01-01")["total"] == 1


def test_history_names_people_and_leaves_agents_unnamed(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op = users[Role.OPERATOR]
    project = _project(db)
    run = _run(db, project, op, n=1)
    _step(db, run, "publish", 3, ended_at=_at(3))

    by_summary = {i["summary"]: i for i in _items(client, auth)["items"]}
    assert by_summary["run.created"]["actor_name"] == "Op"
    assert by_summary["run.completed"]["actor"] == "agent"
    assert by_summary["run.completed"]["actor_name"] is None


def test_history_rule_items_carry_the_rule_version_number(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op = users[Role.OPERATOR]
    project = _project(db)
    run = _run(db, project, op, n=1)
    first = _rule(db, run)
    second = _rule(db, run)
    second.supersedes_id = first.id
    second.author = f"user:{op.id}"
    db.commit()
    _approve(db, second, op)
    _approve(db, first, op, revoked_reason="superseded")

    items = [i for i in _items(client, auth)["items"] if i["kind"] == "rule"]
    labels = {(i["summary"], i["rule_version_label"]) for i in items}
    assert ("rule.approved", "v2") in labels and ("rule.revoked", "v1") in labels
    assert ("rule.proposed", "v1") in labels and ("rule.proposed", "v2") in labels
    by_version = {i["rule_version_label"]: i for i in items if i["summary"] == "rule.proposed"}
    assert by_version["v1"]["actor"] == "test" and by_version["v2"]["actor"] == str(op.id)
    assert by_version["v2"]["actor_name"] == "Op"
    assert all(
        i["rule_version_label"] is None for i in _items(client, auth)["items"] if i["kind"] == "run"
    )


# --- audit --------------------------------------------------------------------------------


def test_audit_of_an_unknown_run_is_404(client: TestClient, auth: dict[str, str]) -> None:
    res = _get(client, auth, f"/v1/runs/{uuid.uuid4()}/audit")
    assert res.status_code == 404 and res.json()["error"]["code"] == "RUN_NOT_FOUND"


def test_audit_of_an_empty_run_has_empty_lists(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    run = _run(db, _project(db), users[Role.OPERATOR], iset=None)
    body = _get(client, auth, f"/v1/runs/{run.id}/audit").json()
    assert body == {
        "run_id": str(run.id), "events": [], "input_sets": [], "rule_version_ids": [],
        "llm_calls": [], "previous_run": None, "next_run": None,
    }  # fmt: skip


def test_audit_lists_events_inputs_rules_calls_and_links(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op = users[Role.OPERATOR]
    project = _project(db)
    first = _run(db, project, op, n=1, status="published")
    run = _run(db, project, op, n=2, parent=first, start=dt.date(2025, 4, 1))
    later = _run(db, project, op, n=3, parent=run, status="queued", start=dt.date(2024, 4, 1))
    contract = _version(db, project, op, "MOCK_contract", "contract")
    stale = _version(db, project, op, "MOCK_old", "contract")
    for iset, previous, at in ((OLD_ISET, None, _at(1)), (ISET, OLD_ISET, _at(2))):
        db.add(
            RunInput(run_id=run.id, input_set_id=iset, previous_input_set_id=previous,
                     role="contract", document_version_id=contract.id, sha256="sha-1",
                     s3_key="k", created_at=at)
        )  # fmt: skip
    db.add(
        RunInputExclusion(run_id=run.id, input_set_id=ISET, document_version_id=stale.id,
                          reason="superseded")
    )  # fmt: skip
    rule = _rule(db, run)
    _finding(db, run, "a", rule=rule)
    db.add_all(
        [
            AuditEvent(run_id=run.id, actor="agent", event="input.pinned", target="x",
                       data={"n": 2}, at=_at(2)),
            AuditEvent(run_id=run.id, actor=str(op.id), event="run.created", at=_at(1)),
            AuditEvent(run_id=first.id, actor="agent", event="other.run", at=_at(1)),
            LlmCall(run_id=run.id, task="explain", requested_model="haiku", model="haiku-x",
                    prompt_version="1", outcome="ok", input_tokens=10, output_tokens=5,
                    cost_usd=0.5),
            LlmCall(run_id=run.id, task="explain", requested_model="haiku", model="haiku-x",
                    prompt_version="1", outcome="ok", input_tokens=20, output_tokens=7,
                    cost_usd=0.25),
            LlmCall(run_id=run.id, task="extract", requested_model="sonnet", prompt_version="1",
                    outcome="ok"),
            LlmCall(run_id=first.id, task="explain", requested_model="haiku", prompt_version="1",
                    outcome="ok"),
        ]
    )  # fmt: skip
    db.commit()

    body = _get(client, auth, f"/v1/runs/{run.id}/audit").json()
    assert [e["event"] for e in body["events"]] == ["run.created", "input.pinned"]
    assert body["events"][1] == {
        "at": "2026-03-02T00:00:00Z", "actor": "agent", "event": "input.pinned",
        "target": "x", "data": {"n": 2},
    }  # fmt: skip
    assert body["events"][0]["data"] == {} and body["events"][0]["target"] is None

    assert [s["input_set_id"] for s in body["input_sets"]] == [str(OLD_ISET), str(ISET)]
    assert [s["previous_input_set_id"] for s in body["input_sets"]] == [None, str(OLD_ISET)]
    old, new = body["input_sets"]
    assert len(old["inputs"]) == 1 and len(new["inputs"]) == 2
    pinned = next(i for i in new["inputs"] if not i["excluded"])
    assert pinned == {
        "role": "contract", "title": "MOCK_contract", "version_label": "v1",
        "document_version_id": str(contract.id), "sha256": "sha-1", "excluded": False,
    }  # fmt: skip
    dropped = next(i for i in new["inputs"] if i["excluded"])
    assert dropped["reason"] == "superseded" and dropped["title"] == "MOCK_old"

    assert body["rule_version_ids"] == [str(rule.id)]
    assert body["llm_calls"] == [
        {"task": "explain", "model": "haiku-x", "calls": 2, "input_tokens": 30,
         "output_tokens": 12, "cost_usd": 0.75},
        {"task": "extract", "model": "sonnet", "calls": 1, "input_tokens": 0,
         "output_tokens": 0, "cost_usd": 0.0},
    ]  # fmt: skip
    assert body["previous_run"] == {"id": str(first.id), "run_no": "VL-R1", "status": "published"}
    assert body["next_run"] == {"id": str(later.id), "run_no": "VL-R3", "status": "queued"}
    # Prompts and model output are not stored, so they cannot appear.
    assert "prompt" not in str(body)


# --- RunSummary additions -----------------------------------------------------------------


def test_run_summary_names_the_previous_run_and_the_rule_set(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op = users[Role.OPERATOR]
    project = _project(db)
    first = _run(db, project, op, n=1, status="published")
    second = _run(db, project, op, n=2, parent=first, start=dt.date(2025, 5, 1))
    bare = _run(db, project, op, n=3, start=dt.date(2025, 6, 1))
    old_rule = _rule(db, first)
    new_rule = _rule(db, second)
    new_rule.supersedes_id = old_rule.id
    other = _rule(db, second)
    unapproved = _rule(db, second)
    revoked = _rule(db, second)
    db.commit()
    for rule in (new_rule, other):
        _approve(db, rule, op)
    _approve(db, revoked, op, revoked_reason="wrong")  # revoked: not counted
    _finding(db, second, "a", rule=new_rule)
    _finding(db, second, "b", rule=other)
    _finding(db, second, "c", rule=unapproved)
    _finding(db, second, "d", rule=revoked)
    _finding(db, bare, "a", rule=unapproved)

    by_no = {r["run_no"]: r for r in _get(client, auth, "/v1/runs").json()["items"]}
    assert by_no["VL-R1"]["previous_run_no"] is None
    assert by_no["VL-R2"]["previous_run_no"] == "VL-R1"
    # newest version number is 2 (new_rule supersedes old_rule); two used rules are approved
    assert by_no["VL-R2"]["rules_label"] == "v2 (2)"
    assert by_no["VL-R1"]["rules_label"] is None  # no finding pins a rule
    assert by_no["VL-R3"]["rules_label"] is None  # its only rule has no approval
    detail = _get(client, auth, f"/v1/runs/{second.id}").json()
    assert detail["previous_run_no"] == "VL-R1" and detail["rules_label"] == "v2 (2)"


def test_history_and_summaries_use_a_fixed_number_of_queries(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op = users[Role.OPERATOR]
    made: list[Any] = []

    def grow(count: int) -> None:
        for _ in range(count):
            n = len(made) + 1
            project = _project(db, f"Q{n}")
            parent = _run(db, project, op, n=n, status="published")
            run = _run(db, project, op, n=n + 10, parent=parent, start=dt.date(2025, 5, 1))
            rule = _rule(db, run)
            _approve(db, rule, op)
            _finding(db, run, "a", rule=rule)
            _step(db, run, "publish", 3, ended_at=_at(3))
            _version(db, project, op, f"MOCK_doc{n}")
            db.add(AuditEvent(run_id=run.id, actor="agent", event="x", at=_at(2)))
            db.commit()
            made.append(run)

    def measure() -> tuple[int, int, int]:
        return (
            _statements(client, auth, "/v1/history"),
            _statements(client, auth, "/v1/runs"),
            _statements(client, auth, f"/v1/runs/{made[0].id}/audit"),
        )

    grow(1)
    _statements(client, auth, "/v1/runs")  # warm the session factory
    few = measure()
    grow(6)
    assert measure() == few


def test_a_supersedes_loop_does_not_hang_the_history(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    from covlens.api.run_view import MAX_RULE_CHAIN

    op = users[Role.OPERATOR]
    run = _run(db, _project(db), op, n=1)
    a, b = _rule(db, run), _rule(db, run)
    a.supersedes_id, b.supersedes_id = b.id, a.id
    db.commit()

    labels = {i["rule_version_label"] for i in _items(client, auth)["items"] if i["kind"] == "rule"}
    assert labels == {f"v{MAX_RULE_CHAIN}"}
