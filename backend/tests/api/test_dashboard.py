"""F-06 (dashboard half): the dashboard, the checks still to be received and report additions."""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from covlens.api.routes.uploads import get_storage
from covlens.db.models.accounts import Project, User
from covlens.db.models.documents import CellMapping, Document, DocumentVersion, ModelCell
from covlens.db.models.findings import Explanation, Finding, Question
from covlens.db.models.review import (
    FollowUp,
    Publication,
    ReportDraft,
    WatchlistProposal,
)
from covlens.db.models.rules import Approval, RuleVersion
from covlens.db.models.runs import Run
from covlens.domain.types import Role
from covlens.storage.s3 import S3Storage

ISET = uuid.UUID("11111111-1111-4111-8111-111111111111")
NOW = dt.datetime(2026, 8, 5, 9, 0, tzinfo=dt.UTC)  # Q3 2026 is running; Q1 and Q2 have ended
FIRST_APPROVAL = dt.datetime(2026, 2, 10, tzinfo=dt.UTC)
Q1, Q2, Q3 = (
    (dt.date(2026, 1, 1), dt.date(2026, 3, 31)),
    (dt.date(2026, 4, 1), dt.date(2026, 6, 30)),
    (dt.date(2026, 7, 1), dt.date(2026, 9, 30)),
)


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("covlens.api.routes.dashboard._now", lambda: NOW)


def _get(client: TestClient, auth: dict[str, str], url: str) -> Any:
    return client.get(url, headers=auth)


_run_counter = 0


def _run(
    db: Session,
    project: Project,
    user: User,
    status: str,
    period: tuple[dt.date, dt.date],
    *,
    reason: str | None = "quarter_close",
    created: dt.datetime | None = None,
) -> Run:
    global _run_counter
    _run_counter += 1
    run = Run(
        project_id=project.id,
        run_no=f"{project.code}-R{_run_counter}",
        period_start=period[0],
        period_end=period[1],
        tz="UTC",
        reference_date=period[1],
        status=status,
        current_node="intake",
        current_input_set_id=ISET,
        missing=[],
        requested_by=user.id,
        reason=reason,
        created_at=created
        or dt.datetime(2026, 1, 1, tzinfo=dt.UTC) + dt.timedelta(minutes=_run_counter),
    )
    db.add(run)
    db.commit()
    return run


def _finding(
    db: Session, run: Run, verdict: str, key: str | None = None, next_date: dt.date | None = None
) -> Finding:
    row = Finding(
        run_id=run.id, input_set_id=ISET, item_key=key or f"k{uuid.uuid4().hex[:6]}", stage=2,
        verdict=verdict, reason_codes=[], flags=[], evidence=[], next_test_date=next_date,
    )  # fmt: skip
    db.add(row)
    db.commit()
    return row


def _asset(db: Session, code: str, **over: Any) -> Project:
    row = Project(code=code, name=f"MOCK {code}", language="en", config_key="generic", **over)
    db.add(row)
    db.commit()
    return row


def _rule(db: Session, project: Project, run: Run, slot: str) -> RuleVersion:
    row = RuleVersion(
        project_id=project.id, slot_key=slot, run_id=run.id, input_set_id=ISET, metric="m",
        comparator=">=", threshold={}, formula_id="f", input_refs=[], evidence_ids=[],
        basis_clause_hashes=[], status="pending_approval", author="user:x",
    )  # fmt: skip
    db.add(row)
    db.commit()
    return row


def _document(
    db: Session, project: Project, role: str = "model", status: str = "done"
) -> DocumentVersion:
    doc = Document(
        project_id=project.id, role=role, folder="f", title=f"MOCK {uuid.uuid4().hex[:4]}"
    )
    db.add(doc)
    db.flush()
    version = DocumentVersion(
        document_id=doc.id, version_label="v1", language="en", s3_key=f"k/{uuid.uuid4()}",
        sha256=uuid.uuid4().hex, size=1, mime="text/plain", ingest_status=status,
    )  # fmt: skip
    db.add(version)
    db.commit()
    return version


def _mapping(db: Session, project: Project, metric: str) -> CellMapping:
    cell = ModelCell(
        document_version_id=_document(db, project).id, sheet="S", cell="A1", value_num=Decimal(1)
    )
    db.add(cell)
    db.flush()
    row = CellMapping(
        project_id=project.id, metric=metric, model_cell_id=cell.id, status="proposed"
    )
    db.add(row)
    db.commit()
    return row


def _approve(
    db: Session, kind: str, target: uuid.UUID, user: User, at: dt.datetime = FIRST_APPROVAL
) -> Approval:
    row = Approval(
        target_kind=kind, target_id=target, approved_by=user.id, scope="long_term",
        basis_clause_hashes=[], approved_at=at,
    )  # fmt: skip
    db.add(row)
    db.commit()
    return row


def _ready(
    db: Session, user: User, code: str, at: dt.datetime = FIRST_APPROVAL, **over: Any
) -> tuple[Project, Run]:
    """An asset whose rule and mapping are approved. The run that proposed the rule is an
    invalidated 2020 run without a reason, so it takes part in no figure."""
    project = _asset(db, code, **over)
    origin = _run(
        db, project, user, "invalidated", (dt.date(2020, 1, 1), dt.date(2020, 3, 31)), reason=None
    )
    _approve(db, "rule", _rule(db, project, origin, "s1").id, user, at)
    _approve(db, "mapping", _mapping(db, project, "m1").id, user, at)
    return project, origin


# --- checks/due ---------------------------------------------------------------------------


def _due(client: TestClient, auth: dict[str, str], suffix: str = "") -> list[dict[str, Any]]:
    body = _get(client, auth, f"/v1/checks/due{suffix}").json()
    assert body["total"] == len(body["items"])
    return list(body["items"])


def test_due_requires_a_token(client: TestClient) -> None:
    assert client.get("/v1/checks/due").status_code == 401
    assert client.get("/v1/dashboard").status_code == 401


def test_nothing_is_due_before_the_first_approval(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    project = _asset(db, "AA")
    run = _run(
        db,
        project,
        users[Role.OPERATOR],
        "invalidated",
        (dt.date(2020, 1, 1), dt.date(2020, 3, 31)),
    )
    _rule(db, project, run, "s1")  # proposed, not approved
    _mapping(db, project, "m1")
    assert _due(client, auth) == []


def test_every_ended_period_since_the_first_approval_is_due(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    project, _ = _ready(db, users[Role.OPERATOR], "AA")
    items = _due(client, auth)
    assert [i["period_label"] for i in items] == ["2026 Q1", "2026 Q2"]  # Q3 is still running
    assert items[0]["period"] == {"start": "2026-01-01", "end": "2026-03-31", "tz": "UTC"}
    assert items[0]["project"] == {"id": str(project.id), "code": "AA", "name": "MOCK AA"}
    assert items[0]["test_date"] is None


def test_a_run_for_the_period_takes_it_off_the_list_unless_invalidated(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op = users[Role.OPERATOR]
    project, _ = _ready(db, op, "AA")
    q1 = _run(db, project, op, "failed", Q1)  # any status other than invalidated counts
    assert [i["period_label"] for i in _due(client, auth)] == ["2026 Q2"]
    q1.status = "invalidated"
    db.commit()
    assert [i["period_label"] for i in _due(client, auth)] == ["2026 Q1", "2026 Q2"]


def test_other_periods_do_not_hide_a_due_period(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op = users[Role.OPERATOR]
    project, _ = _ready(db, op, "AA")
    _run(db, project, op, "published", (dt.date(2026, 1, 1), dt.date(2026, 6, 30)))  # a half
    assert [i["period_label"] for i in _due(client, auth)] == ["2026 Q1", "2026 Q2"]


def test_archived_and_not_ready_assets_are_left_out(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op = users[Role.OPERATOR]
    _ready(db, op, "AR", archived=True)
    half, _ = _ready(db, op, "HF")
    _mapping(db, half, "m2")  # a mapping that nobody approved
    revoked, _ = _ready(db, op, "RV")
    db.query(Approval).filter(
        Approval.target_id.in_(select(RuleVersion.id).where(RuleVersion.project_id == revoked.id))
    ).update({"revoked_reason": "basis changed"}, synchronize_session=False)
    db.commit()
    _ready(db, op, "OK")
    assert {i["project"]["code"] for i in _due(client, auth)} == {"OK"}


def test_project_filter_and_ordering(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op = users[Role.OPERATOR]
    a, _ = _ready(db, op, "BB", dt.datetime(2026, 5, 1, tzinfo=dt.UTC))
    b, _ = _ready(db, op, "AA")
    got = [(i["period_label"], i["project"]["code"]) for i in _due(client, auth)]
    assert got == [("2026 Q1", "AA"), ("2026 Q2", "AA"), ("2026 Q2", "BB")]
    assert [i["project"]["code"] for i in _due(client, auth, f"?project_id={a.id}")] == ["BB"]
    assert len(_due(client, auth, f"?project_id={b.id}")) == 2
    assert _due(client, auth, f"?project_id={uuid.uuid4()}") == []


def test_semiannual_assets_use_halves_and_annual_ones_are_not_listed(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op = users[Role.OPERATOR]
    _ready(db, op, "SA", check_cycle="semiannual")
    _ready(db, op, "AN", check_cycle="annual")
    items = _due(client, auth)
    assert [(i["period_label"], i["project"]["code"]) for i in items] == [("2026 H1", "SA")]


def test_period_follows_the_asset_time_zone(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op = users[Role.OPERATOR]
    # 16:00 UTC on 31 March is 1 April in Seoul: the first period is Q2.
    _ready(db, op, "KR", dt.datetime(2026, 3, 31, 16, tzinfo=dt.UTC), timezone="Asia/Seoul")
    items = _due(client, auth)
    assert [i["period_label"] for i in items] == ["2026 Q2"]
    assert items[0]["period"]["tz"] == "Asia/Seoul"


def test_an_unknown_time_zone_skips_only_that_asset(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op = users[Role.OPERATOR]
    _ready(db, op, "BAD", timezone="Mars/Base")
    _ready(db, op, "OK")
    assert {i["project"]["code"] for i in _due(client, auth)} == {"OK"}


def test_test_date_is_the_next_test_date_inside_the_period(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op = users[Role.OPERATOR]
    project, _ = _ready(db, op, "AA")
    earlier = _run(db, project, op, "published", (dt.date(2025, 10, 1), dt.date(2025, 12, 31)))
    _finding(db, earlier, "caution", next_date=dt.date(2026, 5, 20))
    _finding(db, earlier, "caution", next_date=dt.date(2026, 6, 10))
    _finding(db, earlier, "normal", next_date=dt.date(2027, 1, 1))
    failed = _run(db, project, op, "failed", (dt.date(2025, 7, 1), dt.date(2025, 9, 30)))
    _finding(db, failed, "caution", next_date=dt.date(2026, 2, 1))  # failed runs give no dates
    by_label = {i["period_label"]: i["test_date"] for i in _due(client, auth)}
    assert by_label == {"2026 Q1": None, "2026 Q2": "2026-05-20"}


# --- dashboard ----------------------------------------------------------------------------


def _seed(db: Session, op: User) -> dict[str, Any]:
    """Asset AA: published Q1 run (breach, caution, normal), Q2 run waiting review
    (undeterminable), a failed 2025 run with a breach; Q3 is running. Asset CC has a clean run."""
    aa, origin = _ready(db, op, "AA")
    q1 = _run(db, aa, op, "published", Q1, created=dt.datetime(2026, 4, 5, tzinfo=dt.UTC))
    q2 = _run(db, aa, op, "waiting_review", Q2, reason="document_revision",
              created=dt.datetime(2026, 7, 5, tzinfo=dt.UTC))  # fmt: skip
    old = _run(db, aa, op, "failed", (dt.date(2025, 10, 1), dt.date(2025, 12, 31)))
    _finding(db, q1, "suspected_breach")
    _finding(db, q1, "caution")
    _finding(db, q1, "normal")
    _finding(db, q2, "undeterminable")
    _finding(db, old, "suspected_breach")
    # A finding of a replaced round is not counted.
    stale = Finding(
        run_id=q2.id, input_set_id=uuid.uuid4(), item_key="old", stage=2,
        verdict="suspected_breach", reason_codes=[], flags=[], evidence=[],
    )  # fmt: skip
    db.add(stale)
    cc, _ = _ready(db, op, "CC")
    cc_run = _run(db, cc, op, "published", Q1, created=dt.datetime(2026, 4, 6, tzinfo=dt.UTC))
    _finding(db, cc_run, "normal")
    d1 = ReportDraft(run_id=q1.id, input_set_id=ISET, version=1, sections=[])
    db.add(d1)
    db.flush()
    db.add(
        Publication(
            run_id=q1.id, version=2, report_draft_id=d1.id, published_by="auto", s3_key="p",
            published_at=dt.datetime(2026, 4, 8, tzinfo=dt.UTC),
        )
    )  # fmt: skip
    db.commit()
    return {"aa": aa, "cc": cc, "q1": q1, "q2": q2, "origin": origin}


def test_dashboard_on_an_empty_database(client: TestClient, auth: dict[str, str]) -> None:
    body = _get(client, auth, "/v1/dashboard").json()
    assert body["kpis"] == {
        "assets": 0, "checks_done": 0, "checks_total": 0, "suspected_breach": 0,
        "caution": 0, "undeterminable": 0, "review_pending": 0,
    }  # fmt: skip
    assert body["status_counts"] == {} and body["todos"] == [] and body["recent_runs"] == []
    assert [p["key"] for p in body["periods"]] == ["2026 Q3"]  # the current period only
    assert body["period"] is None and body["refreshed_at"] == "2026-08-05T09:00:00Z"


def test_dashboard_figures_come_from_the_rows(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    _seed(db, users[Role.OPERATOR])
    _asset(db, "ZZ", archived=True)
    body = _get(client, auth, "/v1/dashboard").json()
    assert body["kpis"] == {
        "assets": 2,
        "checks_done": 2,  # the published runs of AA and CC
        "checks_total": 5,  # 4 runs that are not invalidated + CC's Q2, which is due
        # Verdicts come from each asset's newest usable run only: AA's Q2 run and CC's run. Q1's
        # breach and caution belong to an older run of AA; the failed run and the replaced
        # round never count.
        "suspected_breach": 0,
        "caution": 0,
        "undeterminable": 1,
        "review_pending": 1,
    }
    assert body["status_counts"] == {
        "published": 2, "waiting_review": 1, "failed": 1, "invalidated": 2,
    }  # fmt: skip
    assert body["period"] is None
    assert [p["key"] for p in body["periods"]] == [
        "2026 Q3", "2026 Q2", "2026 Q1", "2025 Q4", "2020 Q1",
    ]  # fmt: skip


def test_dashboard_figures_change_with_the_rows(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    seeded = _seed(db, users[Role.OPERATOR])
    seeded["q2"].status = "published"
    db.commit()
    kpis = _get(client, auth, "/v1/dashboard").json()["kpis"]
    assert (kpis["checks_done"], kpis["review_pending"]) == (3, 0)


def test_dashboard_period_limits_every_figure(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    _seed(db, users[Role.OPERATOR])
    q1 = _get(client, auth, "/v1/dashboard?period=2026%20Q1").json()
    assert q1["period"] == "2026 Q1"
    assert q1["kpis"] == {
        "assets": 2, "checks_done": 2, "checks_total": 2, "suspected_breach": 1,
        "caution": 1, "undeterminable": 0, "review_pending": 0,
    }  # fmt: skip
    assert q1["status_counts"] == {"published": 2}
    assert {r["period_label"] for r in q1["recent_runs"]} == {"2026 Q1"}

    q2 = _get(client, auth, "/v1/dashboard?period=2026%20Q2").json()
    assert q2["kpis"] == {
        "assets": 2, "checks_done": 0, "checks_total": 2, "suspected_breach": 0,  # run + due
        "caution": 0, "undeterminable": 1, "review_pending": 1,
    }  # fmt: skip

    q3 = _get(client, auth, "/v1/dashboard?period=2026%20Q3").json()
    assert q3["kpis"]["checks_total"] == 0 and q3["status_counts"] == {}
    assert q3["risky_assets"] == [] and q3["recent_runs"] == []


def test_dashboard_rejects_a_period_it_cannot_read(
    client: TestClient, auth: dict[str, str]
) -> None:
    response = _get(client, auth, "/v1/dashboard?period=last-quarter")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_PERIOD"


def test_risky_assets_have_a_suspected_breach_or_an_undeterminable_finding(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    seeded = _seed(db, users[Role.OPERATOR])
    risky = _get(client, auth, "/v1/dashboard").json()["risky_assets"]
    assert [p["code"] for p in risky] == ["AA"]
    assert risky[0]["id"] == str(seeded["aa"].id) and risky[0]["readiness"] == "ready"
    assert risky[0]["latest_run"]["run_no"] == seeded["q2"].run_no


def test_recent_runs_are_newest_first_with_reason_and_report_version(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    seeded = _seed(db, users[Role.OPERATOR])
    recent = _get(client, auth, "/v1/dashboard").json()["recent_runs"]
    # The invalidated origins are left out.
    assert len(recent) == 4
    first, second, third = recent[:3]
    assert first["run"]["id"] == str(seeded["q2"].id)
    assert (first["period_label"], first["reason"], first["report_version"]) == (
        "2026 Q2", "document_revision", None,
    )  # fmt: skip
    assert second["run"]["project"]["code"] == "CC"
    assert third["run"]["id"] == str(seeded["q1"].id)
    assert (third["period_label"], third["reason"], third["report_version"]) == (
        "2026 Q1", "quarter_close", 2,
    )  # fmt: skip
    assert third["run"]["counts"]["suspected_breach"] == 1


def test_a_run_started_without_a_reason_is_still_a_recent_run(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    # The reason is optional when a check is started, so it must not hide the run.
    project = _asset(db, "NR")
    run = _run(db, project, users[Role.OPERATOR], "published", Q1, reason=None)
    recent = _get(client, auth, "/v1/dashboard").json()["recent_runs"]
    assert [(r["run"]["id"], r["reason"]) for r in recent] == [(str(run.id), None)]


# --- todos --------------------------------------------------------------------------------


def test_todos_list_follow_ups_failed_documents_and_preparation(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op = users[Role.OPERATOR]
    seeded = _seed(db, op)
    q1 = seeded["q1"]
    # Follow-ups are made by publishing (D-35), so each row hangs off a publication of q1.
    pub = db.scalars(
        select(Publication).where(Publication.run_id == q1.id).order_by(Publication.version.desc())
    ).first()
    assert pub is not None
    on = {"run_id": q1.id, "publication_id": pub.id}
    db.add_all(
        [
            FollowUp(**on, title="late", owner="Ops", due_date=dt.date(2026, 7, 1), status="open"),
            FollowUp(**on, title="undated", status="open"),
            FollowUp(**on, title="soon", due_date=dt.date(2026, 9, 1), status="open"),
            FollowUp(**on, title="finished", due_date=dt.date(2026, 6, 1), status="done"),
        ]
    )
    # DD: two rules of which one is approved, three mappings and none approved.
    dd = _asset(db, "DD")
    origin = _run(
        db, dd, op, "invalidated", (dt.date(2020, 1, 1), dt.date(2020, 3, 31)), reason=None
    )
    _approve(db, "rule", _rule(db, dd, origin, "s1").id, op)
    _rule(db, dd, origin, "s2")
    for metric in ("m1", "m2", "m3"):
        _mapping(db, dd, metric)
    # EE: an indexed contract without rules, and a document that failed to ingest.
    ee = _asset(db, "EE")
    _document(db, ee, "contract")
    _document(db, ee, "reference", status="failed")
    # An archived asset has no to-dos.
    ff = _asset(db, "FF", archived=True)
    _mapping(db, ff, "m1")
    db.commit()

    todos = _get(client, auth, "/v1/dashboard").json()["todos"]
    shape = [(t["kind"], t["task"], t["project"]["code"], t["count"]) for t in todos]
    assert shape == [
        ("decision", "follow_up", "AA", 1),
        ("decision", "follow_up", "AA", 1),
        ("decision", "follow_up", "AA", 1),
        ("decision", "failed_documents", "EE", 1),
        ("prep", "rule_approval", "DD", 1),
        ("prep", "mapping_approval", "DD", 3),
        ("prep", "rule_extraction", "EE", 1),
    ]
    late, soon, undated = todos[:3]
    assert (late["title"], late["owner"], late["due"], late["overdue"]) == (
        "late", "Ops", "2026-07-01", True,
    )  # fmt: skip
    assert (soon["title"], soon["overdue"]) == ("soon", False)
    assert (undated["title"], undated["due"], undated["overdue"]) == ("undated", None, False)
    assert late["report"] == f"{q1.run_no} v2"


# --- fixed query count --------------------------------------------------------------------


def _statements(client: TestClient, auth: dict[str, str], url: str) -> int:
    seen: list[str] = []
    engine = client.app.state.session_factory.kw["bind"].sync_engine  # type: ignore[attr-defined]

    def listener(*args: Any) -> None:
        seen.append(args[2])

    event.listen(engine, "before_cursor_execute", listener)
    try:
        assert client.get(url, headers=auth).status_code == 200
    finally:
        event.remove(engine, "before_cursor_execute", listener)
    return len(seen)


def test_dashboard_and_due_use_a_fixed_number_of_queries(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op = users[Role.OPERATOR]
    made = 0

    def grow(count: int) -> None:
        nonlocal made
        for _ in range(count):
            made += 1
            project, _ = _ready(db, op, f"Q{made}")
            run = _run(db, project, op, "waiting_review", Q1)
            _finding(db, run, "suspected_breach", next_date=dt.date(2026, 5, 20))
            pub = _publish(
                db, run, _draft(db, run, 1), 1, dt.datetime(2026, 5, 1, tzinfo=dt.UTC), "auto"
            )
            db.add(
                FollowUp(
                    run_id=run.id,
                    publication_id=pub.id,
                    title="t",
                    due_date=dt.date(2026, 9, 1),
                    status="open",
                )
            )
            _document(db, project, "reference", status="failed")
            _mapping(db, project, "m9")
            db.commit()

    def measure() -> tuple[int, ...]:
        return tuple(
            _statements(client, auth, url)
            for url in ("/v1/dashboard", "/v1/dashboard?period=2026%20Q1", "/v1/checks/due")
        )

    grow(1)
    _statements(client, auth, "/v1/dashboard")  # warm the session factory
    few = measure()
    grow(6)
    assert measure() == few


# --- reports list and publication detail --------------------------------------------------


@pytest.fixture(autouse=True)
def _storage(app: FastAPI, storage: S3Storage) -> Any:
    # A publication's note is read from its bundle; these rows point at no object.
    app.dependency_overrides[get_storage] = lambda: storage
    yield
    app.dependency_overrides.clear()


def _draft(db: Session, run: Run, version: int, sections: Any = None) -> ReportDraft:
    row = ReportDraft(
        run_id=run.id, input_set_id=ISET, version=version,
        sections=sections or {"basis_hash": "h", "paragraphs": []},
        created_at=dt.datetime(2026, 5, version, tzinfo=dt.UTC),
    )  # fmt: skip
    db.add(row)
    db.commit()
    return row


def _publish(
    db: Session, run: Run, draft: ReportDraft, version: int, at: dt.datetime, by: str
) -> Publication:
    row = Publication(
        run_id=run.id, version=version, report_draft_id=draft.id, published_by=by, s3_key="p",
        published_at=at,
    )  # fmt: skip
    db.add(row)
    db.commit()
    return row


def test_reports_carry_asset_reason_publisher_and_superseded(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op = users[Role.OPERATOR]
    aa, other = _asset(db, "AA"), _asset(db, "BB")
    first = _run(db, aa, op, "published", Q1)
    rerun = _run(db, aa, op, "published", Q1, reason="correction")  # a later run, same period
    later_period = _run(db, aa, op, "published", Q2)
    elsewhere = _run(db, other, op, "published", Q1)
    stamps = {first: 1, rerun: 2, later_period: 3, elsewhere: 4}
    by = {first: str(op.id), rerun: "auto", later_period: "auto", elsewhere: "auto"}
    for run, day in stamps.items():
        _publish(db, run, _draft(db, run, 1), 1, dt.datetime(2026, 6, day, tzinfo=dt.UTC), by[run])

    items = {r["run_id"]: r for r in _get(client, auth, "/v1/reports").json()["items"]}
    assert items[str(first.id)]["superseded"] is True
    assert items[str(rerun.id)]["superseded"] is False
    assert items[str(later_period.id)]["superseded"] is False
    assert items[str(elsewhere.id)]["superseded"] is False
    one = items[str(first.id)]
    assert one["project"] == {"id": str(aa.id), "code": "AA", "name": "MOCK AA"}
    assert (one["reason"], one["published_by_name"]) == ("quarter_close", "Op")
    assert items[str(rerun.id)]["reason"] == "correction"
    assert items[str(rerun.id)]["published_by_name"] is None  # auto
    assert one["period_label"] == "2026 Q1"


def test_a_run_waiting_to_publish_is_a_draft_line_even_without_a_draft(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op = users[Role.OPERATOR]
    aa = _asset(db, "AA")
    waiting = _run(
        db, aa, op, "waiting_publish", Q1, created=dt.datetime(2026, 7, 7, tzinfo=dt.UTC)
    )
    _run(db, aa, op, "waiting_review", Q2)  # not listed: no draft, not waiting to publish
    body = _get(client, auth, "/v1/reports?published=false").json()
    assert body["total"] == 1
    (item,) = body["items"]
    assert item["run_id"] == str(waiting.id) and item["published"] is False
    assert item["version"] is None and item["publication_id"] is None
    assert item["updated_at"] == "2026-07-07T00:00:00Z" and item["superseded"] is False
    assert _get(client, auth, "/v1/reports?published=true").json()["total"] == 0


def test_publication_detail_reads_the_stored_forms(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    op = users[Role.OPERATOR]
    aa = _asset(db, "AA")
    run = _run(db, aa, op, "published", Q1)
    v1 = _publish(db, run, _draft(db, run, 1), 1, dt.datetime(2026, 6, 1, tzinfo=dt.UTC), "auto")
    sections = {
        "basis_hash": "h",
        "paragraphs": [
            {"item_key": None, "sentences": [{"sentence": "Because.", "evidence_ids": []}]}
        ],
    }
    v2 = _publish(
        db, run, _draft(db, run, 2, sections), 2, dt.datetime(2026, 6, 9, tzinfo=dt.UTC), str(op.id)
    )
    breach = _finding(db, run, "suspected_breach", "availability")
    _finding(db, run, "normal", "other")
    db.add(
        WatchlistProposal(
            run_id=run.id, finding_id=breach.id, reason="watch", recheck_date=dt.date(2026, 9, 1)
        )
    )
    explanation = Explanation(finding_id=breach.id, factors=[], unexplained=False)
    db.add(explanation)
    db.flush()
    db.add(Question(explanation_id=explanation.id, to_role="operator", text="Why?", reason="r"))
    db.commit()

    body = _get(client, auth, f"/v1/publications/{v2.id}").json()
    assert (body["id"], body["run_id"], body["version"]) == (str(v2.id), str(run.id), 2)
    assert body["published_by"] == str(op.id) and body["published_by_name"] == "Op"
    assert (body["previous_publication_id"], body["previous_version"]) == (str(v1.id), 1)
    assert body["project"]["code"] == "AA" and body["run_no"] == run.run_no
    assert body["reference_date"] == Q1[1].isoformat() and body["period_label"] == "2026 Q1"
    assert body["cause_report"][0]["key"] == "p0"
    assert body["cause_report"][0]["sentences"][0]["text"] == "Because."
    assert {r["item_key"]: r["verdict"] for r in body["verdict_table"]} == {
        "availability": "suspected_breach", "other": "normal",
    }  # fmt: skip
    assert body["watchlist"] == [
        {
            "finding_id": str(breach.id),
            "reason": "watch",
            "recheck_date": "2026-09-01",
            "title": "availability",
            "verdict": "suspected_breach",
            "item_key": "availability",
        }
    ]
    assert body["questionnaire"] == ["Why?"]

    first = _get(client, auth, f"/v1/publications/{v1.id}").json()
    assert first["previous_publication_id"] is None and first["previous_version"] is None
    assert first["published_by"] == "auto" and first["published_by_name"] is None
    assert first["cause_report"] == []


def test_unknown_publication_is_404(client: TestClient, auth: dict[str, str]) -> None:
    response = _get(client, auth, f"/v1/publications/{uuid.uuid4()}")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "PUBLICATION_NOT_FOUND"
