"""F-02 (wireframe v3): register and edit assets; list and detail figures come from rows."""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from covlens.db.models.accounts import Project, User
from covlens.db.models.documents import (
    ActualSeries,
    CellMapping,
    Document,
    DocumentVersion,
    ModelCell,
)
from covlens.db.models.findings import Finding
from covlens.db.models.records import AuditEvent
from covlens.db.models.rules import Approval, RuleVersion
from covlens.db.models.runs import Run
from covlens.domain.types import Role

BODY: dict[str, Any] = {
    "name": "Bright Wind",
    "code": "BW",
    "language": "en",
    "profile": {
        "asset_type": "solar",
        "capacity": {"value": 50.5, "unit": "MW"},
        "strategy": "renewables",
        "country": "GB",
    },
    "timezone": "Europe/London",
    "description": "MOCK asset for tests",
    "owner": "Operator One",
}


def _create(client: TestClient, auth: dict[str, str], **over: Any) -> Any:
    return client.post("/v1/projects", headers=auth, json={**BODY, **over})


def _asset(db: Session, code: str = "ZZ", **over: Any) -> Project:
    row = Project(code=code, name="Zed", language="en", config_key="generic", **over)
    db.add(row)
    db.commit()
    return row


def _run(db: Session, project: Project, user: User, status: str, n: int = 1) -> Run:
    run = Run(
        project_id=project.id,
        run_no=f"{project.code}-R{n}",
        period_start=dt.date(2025, 4, 1) + dt.timedelta(days=n),
        period_end=dt.date(2026, 3, 31),
        tz="UTC",
        reference_date=dt.date(2025, 12, 31),
        status=status,
        missing=[],
        requested_by=user.id,
        created_at=dt.datetime(2025, 1, n, tzinfo=dt.UTC),
    )
    db.add(run)
    db.commit()
    return run


def _version(
    db: Session, project: Project, title: str, status: str = "done", label: str = "v1"
) -> DocumentVersion:
    doc = Document(project_id=project.id, role="actuals", folder="f", title=title)
    db.add(doc)
    db.flush()
    version = DocumentVersion(
        document_id=doc.id,
        version_label=label,
        language="en",
        s3_key=f"k/{uuid.uuid4()}",
        sha256=uuid.uuid4().hex,
        size=1,
        mime="text/csv",
        ingest_status=status,
    )
    db.add(version)
    db.commit()
    return version


def _rule(db: Session, project: Project, run: Run, slot: str, formula: str = "f") -> RuleVersion:
    rule = RuleVersion(
        project_id=project.id, slot_key=slot, run_id=run.id, input_set_id=uuid.uuid4(),
        metric="m", comparator=">=", threshold={}, formula_id=formula, input_refs=[],
        evidence_ids=[], basis_clause_hashes=[], status="pending_approval", author="user:x",
    )  # fmt: skip
    db.add(rule)
    db.commit()
    return rule


def _mapping(db: Session, project: Project, version: DocumentVersion, metric: str) -> CellMapping:
    cell = ModelCell(document_version_id=version.id, sheet="S", cell="A1", value_num=Decimal(1))
    db.add(cell)
    db.flush()
    mapping = CellMapping(
        project_id=project.id, metric=metric, model_cell_id=cell.id, status="proposed"
    )
    db.add(mapping)
    db.commit()
    return mapping


def _approve(db: Session, kind: str, target: uuid.UUID, user: User) -> Approval:
    row = Approval(
        target_kind=kind, target_id=target, approved_by=user.id, scope="long_term",
        basis_clause_hashes=[], approved_at=dt.datetime.now(dt.UTC),
    )  # fmt: skip
    db.add(row)
    db.commit()
    return row


# --- POST -------------------------------------------------------------------------------------


def test_create_stores_everything_and_audits(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    resp = _create(client, auth, reviewer="Reviewer One", check_cycle="annual")
    assert resp.status_code == 201
    body = resp.json()
    assert body["code"] == "BW"
    assert body["profile"] == BODY["profile"]
    assert (body["timezone"], body["owner"], body["reviewer"]) == (
        "Europe/London", "Operator One", "Reviewer One",
    )  # fmt: skip
    assert (body["check_cycle"], body["archived"], body["auto_publish"]) == ("annual", False, False)
    assert body["readiness"] == "pending"
    assert body["rules_summary"]["extracted"] is False
    assert body["run_count"] == 0 and body["document_count"] == 0

    row = db.scalars(select(Project).where(Project.code == "BW")).one()
    assert row.config_key == "generic"
    assert row.capacity_value == Decimal("50.5")
    event = db.scalars(select(AuditEvent)).one()
    assert (event.event, event.target, event.actor) == (
        "project.created", str(row.id), str(users[Role.OPERATOR].id),
    )  # fmt: skip
    assert client.get(f"/v1/projects/{row.id}", headers=auth).json() == body


def test_new_asset_uses_a_loadable_generic_profile(
    client: TestClient, auth: dict[str, str]
) -> None:
    from covlens.domain.config import load_project

    assert _create(client, auth).status_code == 201
    assert load_project("generic").code == "generic"


def test_duplicate_code_is_409_even_in_other_case(
    client: TestClient, auth: dict[str, str], project: Project
) -> None:
    for code in ("VL", "vl"):
        resp = _create(client, auth, code=code)
        assert resp.status_code == 409
        assert resp.json()["error"]["code"] == "PROJECT_CODE_TAKEN"


def test_reviewer_may_create_and_anonymous_may_not(
    client: TestClient, reviewer_auth: dict[str, str]
) -> None:
    assert client.post("/v1/projects", json=BODY).status_code == 401
    assert _create(client, reviewer_auth).status_code == 201


def test_create_validates_the_body(client: TestClient, auth: dict[str, str]) -> None:
    assert _create(client, auth, owner="").status_code == 422
    assert _create(client, auth, profile={**BODY["profile"], "country": "FR"}).status_code == 422


def test_only_a_reviewer_may_create_with_auto_publish_on(
    client: TestClient, auth: dict[str, str], reviewer_auth: dict[str, str]
) -> None:
    denied = _create(client, auth, auto_publish=True)
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "INSUFFICIENT_ROLE"
    assert _create(client, auth, auto_publish=False).status_code == 201
    assert _create(client, reviewer_auth, code="BX", auto_publish=True).status_code == 201


# --- PATCH ------------------------------------------------------------------------------------


def test_patch_changes_only_the_given_fields(
    client: TestClient, auth: dict[str, str], db: Session
) -> None:
    created = _create(client, auth, reviewer="Rev").json()
    resp = client.patch(
        f"/v1/projects/{created['id']}",
        headers=auth,
        json={"owner": "New Owner", "archived": True, "reviewer": None},
    )
    assert resp.status_code == 200
    after = resp.json()
    assert (after["owner"], after["archived"], after["reviewer"]) == ("New Owner", True, None)
    unchanged = {k: v for k, v in created.items() if k not in {"owner", "archived", "reviewer"}}
    assert {k: after[k] for k in unchanged} == unchanged
    event = db.scalars(select(AuditEvent).where(AuditEvent.event == "project.updated")).one()
    assert event.data == {"fields": ["archived", "owner", "reviewer"], "archived": True}


def test_auto_publish_change_needs_a_reviewer(
    client: TestClient, auth: dict[str, str], reviewer_auth: dict[str, str]
) -> None:
    url = f"/v1/projects/{_create(client, auth).json()['id']}"
    denied = client.patch(url, headers=auth, json={"auto_publish": True})
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "INSUFFICIENT_ROLE"
    assert client.get(url, headers=auth).json()["auto_publish"] is False
    ok = client.patch(url, headers=reviewer_auth, json={"auto_publish": True})
    assert (ok.status_code, ok.json()["auto_publish"]) == (200, True)
    # Same value or another field: an operator may still edit the asset.
    assert client.patch(url, headers=auth, json={"auto_publish": True}).status_code == 200
    other = client.patch(url, headers=auth, json={"owner": "Someone"})
    assert (other.status_code, other.json()["owner"]) == (200, "Someone")
    assert client.patch(url, headers=auth, json={"auto_publish": False}).status_code == 403


def test_patch_profile_and_back_from_archived(client: TestClient, auth: dict[str, str]) -> None:
    created = _create(client, auth).json()
    url = f"/v1/projects/{created['id']}"
    profile = {**BODY["profile"], "capacity": {"value": 2, "unit": "GW"}, "country": "MX"}
    assert client.patch(url, headers=auth, json={"archived": True}).json()["archived"] is True
    after = client.patch(url, headers=auth, json={"profile": profile, "archived": False}).json()
    assert after["profile"] == profile and after["archived"] is False


def test_patch_leaves_rules_and_runs_alone(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    asset = _asset(db)
    run = _run(db, asset, users[Role.OPERATOR], "published")
    rule = _rule(db, asset, run, "s1")
    _approve(db, "rule", rule.id, users[Role.OPERATOR])
    client.patch(f"/v1/projects/{asset.id}", headers=auth, json={"archived": True, "name": "N"})
    detail = client.get(f"/v1/projects/{asset.id}", headers=auth).json()
    assert detail["rules_summary"]["rules_approved"] == 1
    assert detail["run_count"] == 1
    assert db.scalars(select(Approval)).one().revoked_reason is None


def test_patch_without_changes_writes_no_audit_event(
    client: TestClient, auth: dict[str, str], db: Session
) -> None:
    created = _create(client, auth).json()
    assert client.patch(f"/v1/projects/{created['id']}", headers=auth, json={}).status_code == 200
    assert db.scalars(select(AuditEvent).where(AuditEvent.event == "project.updated")).all() == []


def test_patch_unknown_is_404_and_required_fields_cannot_be_cleared(
    client: TestClient, auth: dict[str, str]
) -> None:
    resp = client.patch(f"/v1/projects/{uuid.uuid4()}", headers=auth, json={"name": "x"})
    assert resp.status_code == 404 and resp.json()["error"]["code"] == "PROJECT_NOT_FOUND"
    created = _create(client, auth).json()
    resp = client.patch(f"/v1/projects/{created['id']}", headers=auth, json={"owner": None})
    assert resp.status_code == 422 and resp.json()["error"]["code"] == "FIELD_NOT_NULLABLE"
    assert client.patch(f"/v1/projects/{created['id']}", json={}).status_code == 401


# --- list and detail figures -------------------------------------------------------------------


def test_readiness_follows_approvals(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    user = users[Role.OPERATOR]
    asset = _asset(db)
    run = _run(db, asset, user, "published")
    version = _version(db, asset, "MOCK model")
    r1, r2 = _rule(db, asset, run, "s1"), _rule(db, asset, run, "s2")
    m1 = _mapping(db, asset, version, "metric_a")

    def detail() -> dict[str, Any]:
        return client.get(f"/v1/projects/{asset.id}", headers=auth).json()  # type: ignore[no-any-return]

    def listed() -> dict[str, Any]:
        return client.get("/v1/projects", headers=auth).json()["items"][0]  # type: ignore[no-any-return]

    assert detail()["rules_summary"] == {
        "extracted": True, "rules_approved": 0, "rules_total": 2,
        "mappings_approved": 0, "mappings_total": 1,
    }  # fmt: skip
    assert detail()["readiness"] == listed()["readiness"] == "pending"

    for target, kind in ((r1.id, "rule"), (m1.id, "mapping")):
        _approve(db, kind, target, user)
    assert detail()["readiness"] == "pending"  # one rule still open

    approval = _approve(db, "rule", r2.id, user)
    assert detail()["readiness"] == listed()["readiness"] == "ready"
    assert detail()["rules_summary"]["rules_approved"] == 2

    approval.revoked_reason = "basis_changed"  # SR-24
    db.commit()
    assert detail()["readiness"] == "pending"


def test_only_the_newest_rule_version_per_slot_counts(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    asset = _asset(db)
    run = _run(db, asset, users[Role.OPERATOR], "published")
    old = _rule(db, asset, run, "s1")
    _approve(db, "rule", old.id, users[Role.OPERATOR])
    _rule(db, asset, run, "s1")  # revised, not approved yet
    summary = client.get(f"/v1/projects/{asset.id}", headers=auth).json()["rules_summary"]
    assert (summary["rules_approved"], summary["rules_total"]) == (0, 1)


def test_reference_rules_without_a_formula_are_not_counted(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    # D-54: they feed no calculation, so they must not keep an asset from looking ready.
    asset = _asset(db)
    run = _run(db, asset, users[Role.OPERATOR], "published")
    core = _rule(db, asset, run, "availability")
    _rule(db, asset, run, "termination_event", formula="")
    _approve(db, "rule", core.id, users[Role.OPERATOR])
    summary = client.get(f"/v1/projects/{asset.id}", headers=auth).json()["rules_summary"]
    assert (summary["rules_approved"], summary["rules_total"]) == (1, 1)


def test_model_assumption_rule_is_approved_through_its_mapping(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    # D-43 (2): no review request is made for the rule, so the mapping's approval is its own.
    asset = _asset(db)
    run = _run(db, asset, users[Role.OPERATOR], "published")
    mapping = _mapping(db, asset, _version(db, asset, "model", "done"), "availability_pct")
    rule = _rule(db, asset, run, "availability_pct_model_assumption")
    rule.author = f"mapping:{mapping.id}"
    db.commit()

    def counts() -> tuple[int, int]:
        s = client.get(f"/v1/projects/{asset.id}", headers=auth).json()["rules_summary"]
        return s["rules_approved"], s["rules_total"]

    assert counts() == (0, 1)
    _approve(db, "mapping", mapping.id, users[Role.OPERATOR])
    assert counts() == (1, 1)
    items = client.get(f"/v1/projects/{asset.id}/rules", headers=auth).json()["items"]
    assert [len(i["approvals"]) for i in items] == [1]
    detail = client.get(f"/v1/rule-versions/{rule.id}", headers=auth).json()
    assert len(detail["approvals"]) == 1
    assert detail["approvals"][0]["approved_by_name"] == users[Role.OPERATOR].display_name


def test_run_counts_and_review_pending(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    asset, other = _asset(db), _asset(db, "YY")
    user = users[Role.OPERATOR]

    def numbers() -> tuple[int, int]:
        d = client.get(f"/v1/projects/{asset.id}", headers=auth).json()
        return d["run_count"], d["review_pending"]

    assert numbers() == (0, 0)
    _run(db, asset, user, "published", 1)
    assert numbers() == (1, 0)
    _run(db, asset, user, "waiting_review", 2)
    _run(db, asset, user, "waiting_supplement", 3)
    _run(db, other, user, "waiting_review", 4)
    assert numbers() == (3, 1)
    items = {p["code"]: p for p in client.get("/v1/projects", headers=auth).json()["items"]}
    assert (items["ZZ"]["review_pending"], items["YY"]["review_pending"]) == (1, 1)


def test_documents_ready_counts_newest_versions_that_finished_ingest(
    client: TestClient, auth: dict[str, str], db: Session
) -> None:
    asset = _asset(db)
    _version(db, asset, "ready", "done")
    _version(db, asset, "queued", "queued")
    _version(db, asset, "broken", "failed")
    revised = _version(db, asset, "revised", "done")
    db.add(
        DocumentVersion(
            document_id=revised.document_id,
            version_label="v2",
            language="en",
            s3_key="k2",
            sha256=uuid.uuid4().hex,
            size=1,
            mime="text/csv",
            ingest_status="running",
        )
    )
    db.commit()
    detail = client.get(f"/v1/projects/{asset.id}", headers=auth).json()
    assert (detail["document_count"], detail["documents_ready"]) == (4, 1)


def test_actuals_figures_and_snapshots(
    client: TestClient, auth: dict[str, str], db: Session
) -> None:
    asset = _asset(db)
    url = f"/v1/projects/{asset.id}"
    assert client.get(url, headers=auth).json()["actuals_count"] == 0
    assert client.get(f"{url}/actuals", headers=auth).json() == {
        "items": [], "total": 0, "series": [], "outages": [], "buckets": [],
    }  # fmt: skip

    version = _version(db, asset, "MOCK actuals Q1", label="2025-Q1")
    for day, unit in ((1, "MWh"), (3, "MWh"), (2, "days")):
        db.add(
            ActualSeries(
                document_version_id=version.id,
                metric="m",
                unit=unit,
                value=Decimal(1),
                ts=dt.datetime(2025, 1, day, 12, tzinfo=dt.UTC),
            )
        )
    _version(db, asset, "MOCK actuals empty")  # no series rows: not a snapshot
    db.commit()

    detail = client.get(url, headers=auth).json()
    assert detail["actuals_count"] == 1
    assert detail["latest_actual_date"] == "2025-01-03"
    listed = client.get("/v1/projects", headers=auth).json()["items"][0]
    assert listed["latest_actual_date"] == "2025-01-03"

    snaps = client.get(f"{url}/actuals", headers=auth).json()
    assert snaps["total"] == 1
    assert snaps["items"][0] == {
        "id": str(version.id), "title": "MOCK actuals Q1", "period_label": "2025-01-01/2025-01-03",
        "nature": "actual", "version": "2025-Q1", "unit": "MWh, days", "validation": "done",
        "document_id": str(version.document_id),
    }  # fmt: skip
    assert client.get(f"/v1/projects/{uuid.uuid4()}/actuals", headers=auth).status_code == 404


@pytest.mark.parametrize(
    ("status", "expected"),
    [("published", "2999-01-01"), ("failed", None)],
)
def test_next_test_date_comes_from_the_latest_runs_findings(
    client: TestClient,
    auth: dict[str, str],
    users: dict[Role, User],
    db: Session,
    status: str,
    expected: str | None,
) -> None:
    asset = _asset(db)
    user = users[Role.OPERATOR]
    old = _run(db, asset, user, "published", 1)
    new = _run(db, asset, user, status, 2)
    for run, day in (
        (old, dt.date(2998, 1, 1)),
        (new, dt.date(2999, 1, 1)),
        (new, dt.date(2000, 1, 1)),
    ):
        db.add(
            Finding(
                run_id=run.id,
                input_set_id=uuid.uuid4(),
                item_key=str(day),
                stage=1,
                verdict="normal",
                reason_codes=[],
                flags=[],
                evidence=[],
                next_test_date=day,
            )
        )
    db.commit()
    detail = client.get(f"/v1/projects/{asset.id}", headers=auth).json()
    assert detail["next_test_date"] == expected
    assert client.get("/v1/projects", headers=auth).json()["items"][0]["next_test_date"] == expected


def test_next_test_date_is_none_without_findings(
    client: TestClient, auth: dict[str, str], db: Session
) -> None:
    asset = _asset(db)
    assert client.get(f"/v1/projects/{asset.id}", headers=auth).json()["next_test_date"] is None


def test_list_includes_archived_assets_with_their_flag_and_profile(
    client: TestClient, auth: dict[str, str], db: Session
) -> None:
    _asset(db, archived=True)
    created = _create(client, auth).json()
    items = {p["code"]: p for p in client.get("/v1/projects", headers=auth).json()["items"]}
    assert items["ZZ"]["archived"] is True and items["ZZ"]["profile"] is None
    assert items["BW"]["archived"] is False and items["BW"]["profile"] == created["profile"]


def test_list_runs_a_fixed_number_of_queries(
    client: TestClient, auth: dict[str, str], users: dict[Role, User], db: Session
) -> None:
    from sqlalchemy import event

    def count_statements(n_assets: int) -> int:
        db.execute(select(1))
        for i in range(n_assets):
            row = Project(code=f"Q{n_assets}{i}", name="q", language="en", config_key="generic")
            db.add(row)
            db.commit()
            _run(db, row, users[Role.OPERATOR], "waiting_review", 1)
        seen: list[str] = []
        engine = client.app.state.session_factory.kw["bind"].sync_engine  # type: ignore[attr-defined]
        listener = lambda *a: seen.append(a[2])  # noqa: E731
        event.listen(engine, "before_cursor_execute", listener)
        try:
            assert client.get("/v1/projects", headers=auth).status_code == 200
        finally:
            event.remove(engine, "before_cursor_execute", listener)
        return len(seen)

    few = count_statements(1)
    many = count_statements(5)
    assert many == few


def _bucket_fixture(db: Session) -> Project:
    asset = _asset(db, code="BK")
    version = _version(db, asset, "MOCK actuals buckets")
    rows = [
        ("gen", "MWh", dt.datetime(2025, 4, 30, 23, 30, tzinfo=dt.UTC), "10.5"),
        ("gen", "MWh", dt.datetime(2025, 4, 1, 0, 0, tzinfo=dt.UTC), "20"),
        ("gen", "MWh", dt.datetime(2025, 4, 2, 0, 0, tzinfo=dt.UTC), None),
        ("gen", "MWh", dt.datetime(2025, 5, 1, 0, 0, tzinfo=dt.UTC), "7"),
        ("gen", "MWh", dt.datetime(2025, 5, 2, 0, 0, tzinfo=dt.UTC), "3"),
        ("avail", "%", dt.datetime(2025, 4, 10, 0, 0, tzinfo=dt.UTC), "99"),
    ]
    for metric, unit, ts, value in rows:
        db.add(
            ActualSeries(
                document_version_id=version.id, metric=metric, unit=unit, ts=ts,
                value=None if value is None else Decimal(value),
            )
        )  # fmt: skip
    db.commit()
    return asset


def test_actuals_monthly_buckets(client: TestClient, auth: dict[str, str], db: Session) -> None:
    asset = _bucket_fixture(db)
    body = client.get(f"/v1/projects/{asset.id}/actuals?bucket=month", headers=auth).json()
    assert body["series"] == []
    assert body["total"] == 1 and len(body["items"]) == 1  # snapshots still listed
    got = [
        (b["metric"], b["unit"], b["month"], b["count"], Decimal(b["sum"]), Decimal(b["mean"]),
         Decimal(b["min"]), Decimal(b["max"]))
        for b in body["buckets"]
    ]  # fmt: skip
    # Ordered by metric, unit, month. 2025-04-30T23:30Z is April (UTC); the null point is
    # left out: April gen has count 2, sum 30.5, mean 15.25.
    assert got == [
        ("avail", "%", "2025-04", 1, Decimal(99), Decimal(99), Decimal(99), Decimal(99)),
        ("gen", "MWh", "2025-04", 2, Decimal("30.5"), Decimal("15.25"), Decimal("10.5"),
         Decimal(20)),
        ("gen", "MWh", "2025-05", 2, Decimal(10), Decimal(5), Decimal(3), Decimal(7)),
    ]  # fmt: skip


def test_actuals_buckets_respect_filters(
    client: TestClient, auth: dict[str, str], db: Session
) -> None:
    asset = _bucket_fixture(db)
    url = f"/v1/projects/{asset.id}/actuals"
    only = client.get(f"{url}?bucket=month&metric=gen", headers=auth).json()["buckets"]
    assert {b["metric"] for b in only} == {"gen"}
    # `to` is inclusive; `from` drops the April points before it.
    window = client.get(
        f"{url}?bucket=month&metric=gen&from=2025-04-30T00:00:00Z&to=2025-05-01T00:00:00Z",
        headers=auth,
    ).json()["buckets"]
    assert [(b["month"], b["count"], Decimal(b["sum"])) for b in window] == [
        ("2025-04", 1, Decimal("10.5")),
        ("2025-05", 1, Decimal(7)),
    ]


def test_actuals_bucket_week_is_rejected(
    client: TestClient, auth: dict[str, str], db: Session
) -> None:
    asset = _bucket_fixture(db)
    res = client.get(f"/v1/projects/{asset.id}/actuals?bucket=week", headers=auth)
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "INVALID_BUCKET"


def test_actuals_without_bucket_keeps_points(
    client: TestClient, auth: dict[str, str], db: Session
) -> None:
    asset = _bucket_fixture(db)
    body = client.get(f"/v1/projects/{asset.id}/actuals", headers=auth).json()
    assert len(body["series"]) == 6
    assert body["buckets"] == []
