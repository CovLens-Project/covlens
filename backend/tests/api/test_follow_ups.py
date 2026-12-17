"""F-06 (follow-ups): list, detail and edit come from rows; creation is a domain function."""

import asyncio
import datetime as dt
import uuid
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from covlens.api.follow_up_view import FollowUpSnapshot, NewFollowUp, create_follow_ups
from covlens.api.schemas.follow_ups import FollowUpFinding
from covlens.db.models.accounts import Project, User
from covlens.db.models.records import AuditEvent
from covlens.db.models.review import FollowUp, Publication, ReportDraft
from covlens.db.models.runs import Run
from covlens.domain.types import FollowUpSource, Role, Verdict

ISET = uuid.UUID("11111111-1111-4111-8111-111111111111")
TODAY = dt.datetime.now(dt.UTC).date()


def _publication(
    db: Session, project: Project, user: User, n: int = 1, version: int = 1
) -> Publication:
    run = Run(
        project_id=project.id, run_no=f"{project.code}-R{n}", period_start=dt.date(2025, 4, 1),
        period_end=dt.date(2026, 3, 31), tz="UTC", reference_date=dt.date(2025, 12, 31),
        status="published", current_node="publish", current_input_set_id=ISET, missing=[],
        requested_by=user.id,
    )  # fmt: skip
    db.add(run)
    db.commit()
    draft = ReportDraft(run_id=run.id, input_set_id=ISET, version=version, sections=[])
    db.add(draft)
    db.commit()
    pub = Publication(
        run_id=run.id, version=version, report_draft_id=draft.id, published_by="MOCK",
        s3_key="p", published_at=dt.datetime(2026, 2, 4, tzinfo=dt.UTC),
    )  # fmt: skip
    db.add(pub)
    db.commit()
    return pub


def _create(url: str, pub: Publication, items: list[NewFollowUp], snap: FollowUpSnapshot) -> None:
    async def go() -> None:
        engine = create_async_engine(url, poolclass=NullPool)
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            await create_follow_ups(session, pub, items, snap)
            await session.commit()
        await engine.dispose()

    asyncio.run(go())


def _make(
    db: Session, url: str, pub: Publication, titles: list[tuple[str, dt.date | None]]
) -> list[FollowUp]:
    _create(url, pub, [NewFollowUp(title=t, due_date=d) for t, d in titles], FollowUpSnapshot())
    rows = db.scalars(
        select(FollowUp).where(FollowUp.publication_id == pub.id).order_by(FollowUp.title)
    )
    return list(rows)


def _seed(db: Session, users: dict[Role, User], url: str) -> list[FollowUp]:
    project = Project(code="VL", name="MOCK VL", language="en", config_key="vl")
    db.add(project)
    db.commit()
    pub = _publication(db, project, users[Role.OPERATOR])
    return _make(
        db, url, pub,
        [
            ("a-yesterday", TODAY - dt.timedelta(days=1)),
            ("b-today", TODAY),
            ("c-future", TODAY + dt.timedelta(days=1)),
            ("d-nodate", None),
        ],
    )  # fmt: skip


def test_create_follow_ups_stores_open_rows_with_the_snapshot(
    db: Session, users: dict[Role, User], test_database_url: str, project: Project
) -> None:
    pub = _publication(db, project, users[Role.OPERATOR])
    snap = FollowUpSnapshot(
        findings=[FollowUpFinding(title="Availability", verdict=Verdict.CAUTION, note="n")],
        cause_status="uncertain",
        review_comment="ok",
    )
    items = [
        NewFollowUp(title="x", source=FollowUpSource.CAUSE, linked=True, owner="Ops"),
        NewFollowUp(title="y"),
    ]
    _create(test_database_url, pub, items, snap)
    rows = list(db.scalars(select(FollowUp).order_by(FollowUp.title)))
    assert [(r.title, r.status, r.source, r.linked, r.log) for r in rows] == [
        ("x", "open", "cause", True, []),
        ("y", "open", "manual", False, []),
    ]
    assert rows[0].publication_id == pub.id and rows[0].run_id == pub.run_id
    assert rows[0].snapshot["cause_status"] == "uncertain"
    assert rows[1].snapshot == rows[0].snapshot


def test_list_filters_overdue_boundary_and_total(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session,
    test_database_url: str,
) -> None:  # fmt: skip
    rows = _seed(db, users, test_database_url)
    by_title = {r.title: r for r in rows}
    body = client.get("/v1/follow-ups", headers=auth).json()
    assert body["total"] == 4
    # Soonest due first, no date last.
    assert [i["title"] for i in body["items"]] == [
        "a-yesterday", "b-today", "c-future", "d-nodate",
    ]  # fmt: skip
    assert [i["overdue"] for i in body["items"]] == [True, False, False, False]
    first = body["items"][0]
    assert first["project"]["code"] == "VL" and first["run_no"] == "VL-R1"
    assert first["report_version"] == 1 and first["period_label"] == "2025-04-01/2026-03-31"

    late = client.get("/v1/follow-ups?overdue=true", headers=auth).json()
    assert [i["title"] for i in late["items"]] == ["a-yesterday"] and late["total"] == 1
    fine = client.get("/v1/follow-ups?overdue=false", headers=auth).json()
    assert fine["total"] == 3 and "a-yesterday" not in {i["title"] for i in fine["items"]}

    # A closed item is never overdue, whatever its date.
    db.execute(
        FollowUp.__table__.update().where(FollowUp.id == by_title["a-yesterday"].id).values(
            status="done"
        )
    )  # fmt: skip
    db.commit()
    assert client.get("/v1/follow-ups?overdue=true", headers=auth).json()["total"] == 0
    opened = client.get("/v1/follow-ups?status=open&limit=1", headers=auth).json()
    assert opened["total"] == 3 and len(opened["items"]) == 1
    done = client.get("/v1/follow-ups?status=done", headers=auth).json()
    assert [i["title"] for i in done["items"]] == ["a-yesterday"]
    assert done["items"][0]["overdue"] is False

    page = client.get("/v1/follow-ups?limit=1&offset=1", headers=auth).json()
    assert page["total"] == 4 and len(page["items"]) == 1


def test_list_filters_by_project(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session,
    test_database_url: str,
) -> None:  # fmt: skip
    rows = _seed(db, users, test_database_url)
    other = Project(code="AT", name="MOCK AT", language="en", config_key="at")
    db.add(other)
    db.commit()
    _make(db, test_database_url, _publication(db, other, users[Role.OPERATOR], n=2), [("z", None)])
    own = client.get(f"/v1/follow-ups?project_id={other.id}", headers=auth).json()
    assert [i["title"] for i in own["items"]] == ["z"]
    assert client.get("/v1/follow-ups", headers=auth).json()["total"] == len(rows) + 1


def test_detail_returns_the_snapshot_and_404_for_unknown_id(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session,
    test_database_url: str, project: Project,
) -> None:  # fmt: skip
    pub = _publication(db, project, users[Role.OPERATOR], version=2)
    snap = FollowUpSnapshot(
        findings=[FollowUpFinding(title="Availability", verdict=Verdict.CAUTION)],
        cause_status="uncertain", cause_note="MOCK note", review_comment="MOCK comment",
    )  # fmt: skip
    _create(
        test_database_url, pub, [NewFollowUp(title="t", source=FollowUpSource.CAUSE_EDITED)], snap
    )
    fu = db.scalars(select(FollowUp)).one()
    body = client.get(f"/v1/follow-ups/{fu.id}", headers=auth).json()
    assert body["report_version"] == 2 and body["publication_id"] == str(pub.id)
    assert body["published_at"].startswith("2026-02-04")
    assert body["source"] == "cause_edited" and body["linked"] is False
    assert body["findings"][0]["title"] == "Availability"
    assert (body["cause_status"], body["cause_note"]) == ("uncertain", "MOCK note")
    assert body["review_comment"] == "MOCK comment" and body["log"] == []
    missing = client.get(f"/v1/follow-ups/{uuid.uuid4()}", headers=auth)
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "FOLLOW_UP_NOT_FOUND"


def _one(db: Session, users: dict[Role, User], url: str) -> FollowUp:
    return _seed(db, users, url)[1]  # b-today, open


def test_patch_null_clears_and_omitted_keeps(
    client: TestClient, reviewer_auth: dict[str, str], users: dict[Role, User], db: Session,
    test_database_url: str,
) -> None:  # fmt: skip
    fu = _one(db, users, test_database_url)
    url = f"/v1/follow-ups/{fu.id}"
    set_ = client.patch(url, json={"owner": "Ops", "due_date": "2031-01-02"}, headers=reviewer_auth)
    assert set_.status_code == 200
    assert (set_.json()["owner"], set_.json()["due_date"]) == ("Ops", "2031-01-02")
    kept = client.patch(url, json={"note": "called them"}, headers=reviewer_auth).json()
    assert (kept["owner"], kept["due_date"]) == ("Ops", "2031-01-02")
    cleared = client.patch(url, json={"owner": None}, headers=reviewer_auth).json()
    assert cleared["owner"] is None and cleared["due_date"] == "2031-01-02"
    cleared = client.patch(url, json={"due_date": None}, headers=reviewer_auth).json()
    assert cleared["due_date"] is None


def test_patch_rejects_blank_and_missing_close_note(
    client: TestClient, reviewer_auth: dict[str, str], users: dict[Role, User], db: Session,
    test_database_url: str,
) -> None:  # fmt: skip
    fu = _one(db, users, test_database_url)
    url = f"/v1/follow-ups/{fu.id}"
    for body in (
        {"note": "   "},
        {"note": ""},
        {"status": "done", "note": " \t\n"},
        {"status": "done"},
    ):
        resp = client.patch(url, json=body, headers=reviewer_auth)
        assert resp.status_code == 422, body
        assert resp.json()["error"]["code"] == "VALIDATION_ERROR"
    assert client.get(url, headers=reviewer_auth).json()["status"] == "open"


def test_patch_close_reopen_and_log_accumulates(
    client: TestClient, reviewer_auth: dict[str, str], users: dict[Role, User], db: Session,
    test_database_url: str,
) -> None:  # fmt: skip
    fu = _one(db, users, test_database_url)
    url = f"/v1/follow-ups/{fu.id}"
    client.patch(url, json={"owner": "Ops"}, headers=reviewer_auth)
    client.patch(url, json={"due_date": "2031-01-02"}, headers=reviewer_auth)
    client.patch(url, json={"owner": "Ops"}, headers=reviewer_auth)  # no change: no line
    client.patch(url, json={"note": "  mailed operator  "}, headers=reviewer_auth)
    closed = client.patch(
        url, json={"status": "done", "note": "operator replied"}, headers=reviewer_auth
    ).json()
    assert closed["status"] == "done" and closed["closed_at"] is not None
    assert closed["overdue"] is False
    reopened = client.patch(url, json={"status": "open"}, headers=reviewer_auth).json()
    assert reopened["status"] == "open" and reopened["closed_at"] is None

    log = reopened["log"]
    assert len(log) == 5
    assert all(e["actor"] == "Rev" for e in log)
    assert [e["text"] for e in log][2:4] == ["mailed operator", "operator replied"]
    assert log[0]["text"].startswith("owner:") and log[1]["text"].startswith("due_date:")
    assert [e["at"] for e in log] == sorted(e["at"] for e in log)

    events = db.scalars(select(AuditEvent).where(AuditEvent.event == "follow_up.updated")).all()
    assert len(events) == 5 and all(e.target == str(fu.id) for e in events)
    assert str(users[Role.REVIEWER].id) == events[0].actor


def test_patch_is_reviewer_only_and_leaves_row_untouched(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session,
    test_database_url: str,
) -> None:  # fmt: skip
    fu = _one(db, users, test_database_url)
    resp = client.patch(f"/v1/follow-ups/{fu.id}", json={"owner": "Ops"}, headers=auth)
    assert resp.status_code == 403
    db.refresh(fu)
    assert fu.owner is None and fu.log == []


def test_list_uses_a_fixed_number_of_queries(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session,
    test_database_url: str, project: Project,
) -> None:  # fmt: skip
    def measure() -> int:
        seen: list[str] = []
        engine = client.app.state.session_factory.kw["bind"].sync_engine  # type: ignore[attr-defined]

        def listener(*args: Any) -> None:
            seen.append(args[2])

        event.listen(engine, "before_cursor_execute", listener)
        try:
            assert client.get("/v1/follow-ups", headers=auth).status_code == 200
        finally:
            event.remove(engine, "before_cursor_execute", listener)
        return len(seen)

    op = users[Role.OPERATOR]
    _make(db, test_database_url, _publication(db, project, op, n=1), [("a", None)])
    measure()  # warm the session factory
    few = measure()
    for n in range(2, 7):
        other = Project(code=f"Q{n}", name="MOCK", language="en", config_key="vl")
        db.add(other)
        db.commit()
        _make(db, test_database_url, _publication(db, other, op, n=n), [("a", None), ("b", None)])
    assert measure() == few
