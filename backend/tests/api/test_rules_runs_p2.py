"""F-06 P2 (rules and runs): mapping detail, alert policy, actuals window, retry, coverage,
market snapshots."""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from covlens.db.models.accounts import Project, User
from covlens.db.models.documents import (
    ActualSeries,
    CellMapping,
    Document,
    DocumentVersion,
    ModelCell,
    OutageEvent,
)
from covlens.db.models.records import AuditEvent
from covlens.db.models.rules import Approval, CoverageReport, RuleVersion
from covlens.db.models.runs import Job, MarketSnapshot, Run
from covlens.domain.types import Role

ISET = uuid.UUID("11111111-1111-4111-8111-111111111111")
OLD_ISET = uuid.UUID("22222222-2222-4222-8222-222222222222")


@pytest.fixture(autouse=True)
def _clean(db: Session) -> None:
    db.execute(text("TRUNCATE jobs, runs, audit_events CASCADE"))
    db.commit()


def _version(db: Session, project: Project, role: str, title: str) -> DocumentVersion:
    doc = Document(project_id=project.id, role=role, folder="f", title=title)
    db.add(doc)
    db.flush()
    version = DocumentVersion(
        document_id=doc.id,
        version_label="v1",
        language="en",
        is_mock=True,
        s3_key=f"MOCK_{uuid.uuid4()}",
        sha256=uuid.uuid4().hex,
        size=1,
        mime="text/csv",
        ingest_status="done",
    )
    db.add(version)
    db.commit()
    return version


def _run(
    db: Session,
    project: Project,
    user: User,
    status: str = "failed",
    start: dt.date = dt.date(2025, 4, 1),
    n: int = 1,
) -> Run:
    run = Run(
        project_id=project.id,
        run_no=f"{project.code}-R{n}",
        period_start=start,
        period_end=dt.date(2026, 3, 31),
        tz="UTC",
        reference_date=dt.date(2025, 12, 31),
        status=status,
        current_input_set_id=ISET,
        missing=[],
        requested_by=user.id,
    )
    db.add(run)
    db.commit()
    return run


# --- GET /mappings/{mid} ----------------------------------------------------------------------


def _mapping(db: Session, project: Project, formula: str | None) -> CellMapping:
    version = _version(db, project, "model", "MOCK model")
    cell = ModelCell(
        document_version_id=version.id,
        sheet="Inputs",
        cell="C5",
        row_label="Availability",
        value_num=Decimal("97.5"),
        formula=formula,
        unit="%",
    )
    db.add(cell)
    db.add_all(
        [
            ModelCell(
                document_version_id=version.id,
                sheet="Inputs",
                cell="B2",
                row_label="Hours up",
                value_num=Decimal(8000),
            ),
            ModelCell(
                document_version_id=version.id,
                sheet="Calc Sheet",
                cell="D4",
                row_label="Note",
                value_text="n/a",
            ),
        ]
    )
    db.flush()
    mapping = CellMapping(
        project_id=project.id,
        metric="availability_pct",
        model_cell_id=cell.id,
        status="approved",
        definition_note="Model counts planned outages as available",
    )
    db.add(mapping)
    db.commit()
    return mapping


def test_mapping_detail_traces_the_formula(
    client: TestClient,
    auth: dict[str, str],
    reviewer_auth: dict[str, str],
    db: Session,
    project: Project,
    users: dict[Role, User],
) -> None:
    mapping = _mapping(db, project, "=B2/LOG10(8760)+'Calc Sheet'!D4+Z99")
    db.add(
        Approval(
            target_kind="mapping",
            target_id=mapping.id,
            approved_by=users[Role.REVIEWER].id,
            scope="long_term",
            basis_clause_hashes=[],
            approved_at=dt.datetime(2025, 1, 1, tzinfo=dt.UTC),
        )
    )
    db.commit()

    # Any role may read.
    body = client.get(f"/v1/mappings/{mapping.id}", headers=reviewer_auth).json()
    assert (body["metric"], body["sheet"], body["cell"], body["status"]) == (
        "availability_pct",
        "Inputs",
        "C5",
        "approved",
    )
    assert Decimal(body["value"]) == Decimal("97.5") and body["unit"] == "%"
    assert body["definition_note"] == "Model counts planned outages as available"
    assert body["is_mock"] is True
    assert body["formula"].startswith("=B2/LOG10")
    # LOG10 is a function, not a cell; the quoted sheet name is read whole.
    assert [(r["sheet"], r["cell"], r["resolved"]) for r in body["formula_refs"]] == [
        ("Inputs", "B2", True),
        ("Calc Sheet", "D4", True),
        ("Inputs", "Z99", False),
    ]
    assert body["formula_refs"][0]["row_label"] == "Hours up"
    assert body["formula_refs"][1]["value"] == "n/a"
    assert [a["approved_by"] for a in body["approvals"]] == [str(users[Role.REVIEWER].id)]


def test_mapping_without_formula_has_no_refs(
    client: TestClient, auth: dict[str, str], db: Session, project: Project
) -> None:
    mapping = _mapping(db, project, None)
    body = client.get(f"/v1/mappings/{mapping.id}", headers=auth).json()
    assert body["formula"] is None and body["formula_refs"] == [] and body["approvals"] == []


def test_mapping_detail_errors(client: TestClient, auth: dict[str, str]) -> None:
    res = client.get(f"/v1/mappings/{uuid.uuid4()}", headers=auth)
    assert res.status_code == 404 and res.json()["error"]["code"] == "MAPPING_NOT_FOUND"
    assert client.get(f"/v1/mappings/{uuid.uuid4()}").status_code == 401


# --- GET /projects/{pid}/alert-policy ---------------------------------------------------------


def test_alert_policy_reads_config_fields_only(
    client: TestClient, auth: dict[str, str], reviewer_auth: dict[str, str], project: Project
) -> None:
    body = client.get(f"/v1/projects/{project.id}/alert-policy", headers=reviewer_auth).json()
    assert body["is_mock"] is True and body["config_key"] == "vl"
    assert Decimal(body["margin_caution_ratio"]) == Decimal("0.05")
    assert Decimal(body["material_deviation_ratio"]) == Decimal("0.10")
    assert body["factor_tree"][0]["metric"] == "availability_pct"
    assert body["market_indicators"] == ["MID", "SYSTEM_PRICE"]
    # Nothing outside the declared fields (no clause patterns, slots or formulas).
    assert set(body) == {
        "project_id", "config_key", "is_mock", "margin_caution_ratio",
        "material_deviation_ratio", "factor_tree", "cause_dictionary", "market_indicators",
    }  # fmt: skip


def test_alert_policy_without_thresholds(
    client: TestClient, auth: dict[str, str], db: Session
) -> None:
    generic = Project(code="GN", name="MOCK generic", language="en", config_key="generic")
    db.add(generic)
    db.commit()
    body = client.get(f"/v1/projects/{generic.id}/alert-policy", headers=auth).json()
    assert body["margin_caution_ratio"] is None and body["factor_tree"] == []


def test_alert_policy_errors(client: TestClient, auth: dict[str, str], project: Project) -> None:
    res = client.get(f"/v1/projects/{uuid.uuid4()}/alert-policy", headers=auth)
    assert res.status_code == 404 and res.json()["error"]["code"] == "PROJECT_NOT_FOUND"
    assert client.get(f"/v1/projects/{project.id}/alert-policy").status_code == 401


# --- GET /projects/{pid}/actuals --------------------------------------------------------------


def test_actuals_window_filters_series_and_outages(
    client: TestClient, auth: dict[str, str], db: Session, project: Project
) -> None:
    version = _version(db, project, "actuals", "MOCK actuals")
    for day in (1, 2, 3):
        for metric in ("availability_pct", "energy_mwh"):
            db.add(
                ActualSeries(
                    document_version_id=version.id,
                    metric=metric,
                    ts=dt.datetime(2025, 1, day, 12, tzinfo=dt.UTC),
                    value=Decimal(day),
                    unit="x",
                )
            )
    for outage_id, start, end in (("O1", 1, 1), ("O2", 3, 4), ("O3", 10, 11)):
        db.add(
            OutageEvent(
                document_version_id=version.id,
                outage_id=outage_id,
                start_ts=dt.datetime(2025, 1, start, 0, tzinfo=dt.UTC),
                end_ts=dt.datetime(2025, 1, end, 23, tzinfo=dt.UTC),
                energy_mwh=Decimal(5),
            )
        )
    db.commit()
    url = f"/v1/projects/{project.id}/actuals"

    everything = client.get(url, headers=auth).json()
    assert len(everything["series"]) == 6 and len(everything["outages"]) == 3
    assert everything["total"] == 1

    window = client.get(
        url,
        params={"metric": "availability_pct", "from": "2025-01-02T00:00:00Z", "to": "2025-01-05"},
        headers=auth,
    ).json()
    assert [p["value"] for p in window["series"]] == ["2.00", "3.00"] or [
        Decimal(p["value"]) for p in window["series"]
    ] == [Decimal(2), Decimal(3)]
    assert {p["metric"] for p in window["series"]} == {"availability_pct"}
    # O2 overlaps the window, O1 ended before it, O3 starts after it.
    assert [o["outage_id"] for o in window["outages"]] == ["O2"]
    # Registered snapshots do not depend on the window.
    assert window["total"] == 1


def test_actuals_errors(client: TestClient, auth: dict[str, str], project: Project) -> None:
    url = f"/v1/projects/{project.id}/actuals"
    res = client.get(url, params={"from": "2025-02-01", "to": "2025-01-01"}, headers=auth)
    assert res.status_code == 422 and res.json()["error"]["code"] == "INVALID_PERIOD"
    assert client.get(f"/v1/projects/{uuid.uuid4()}/actuals", headers=auth).status_code == 404
    assert client.get(url).status_code == 401


# --- POST /runs/{rid}:retry -------------------------------------------------------------------


def test_retry_queues_a_resume_job(
    client: TestClient,
    auth: dict[str, str],
    db: Session,
    project: Project,
    users: dict[Role, User],
) -> None:
    run = _run(db, project, users[Role.OPERATOR])
    res = client.post(f"/v1/runs/{run.id}:retry", headers=auth)
    assert res.status_code == 200 and res.json() == {"status": "queued"}

    db.expire_all()
    assert db.get(Run, run.id).status == "queued"  # type: ignore[union-attr]
    job = db.scalars(select(Job).where(Job.run_id == run.id)).one()
    assert (job.kind, job.status, job.payload) == (
        "run.start",
        "queued",
        {"run_id": str(run.id), "retry": True},
    )
    event = db.scalars(select(AuditEvent).where(AuditEvent.event == "run_retried")).one()
    assert event.actor == f"user:{users[Role.OPERATOR].id}" and event.run_id == run.id

    # A second call finds it queued, not failed, and queues nothing more.
    again = client.post(f"/v1/runs/{run.id}:retry", headers=auth)
    assert again.status_code == 409 and again.json()["error"]["code"] == "RUN_NOT_FAILED"
    assert again.json()["error"]["details"] == {"status": "queued"}
    assert len(db.scalars(select(Job).where(Job.run_id == run.id)).all()) == 1


@pytest.mark.parametrize("status", ["running", "waiting_review", "published"])
def test_retry_refuses_runs_that_have_not_failed(
    client: TestClient,
    auth: dict[str, str],
    db: Session,
    project: Project,
    users: dict[Role, User],
    status: str,
) -> None:
    run = _run(db, project, users[Role.OPERATOR], status)
    assert client.post(f"/v1/runs/{run.id}:retry", headers=auth).status_code == 409
    assert db.scalar(select(Job.id).where(Job.run_id == run.id)) is None


def test_retry_needs_a_token_and_an_existing_run(
    client: TestClient,
    auth: dict[str, str],
    reviewer_auth: dict[str, str],
    db: Session,
    project: Project,
    users: dict[Role, User],
) -> None:
    run = _run(db, project, users[Role.OPERATOR])
    assert client.post(f"/v1/runs/{run.id}:retry").status_code == 401
    db.expire_all()
    assert db.get(Run, run.id).status == "failed"  # type: ignore[union-attr]
    # A reviewer holds every operator permission (05 §1): no role is turned away with 403.
    assert client.post(f"/v1/runs/{run.id}:retry", headers=reviewer_auth).status_code == 200
    res = client.post(f"/v1/runs/{uuid.uuid4()}:retry", headers=auth)
    assert res.status_code == 404 and res.json()["error"]["code"] == "RUN_NOT_FOUND"


# --- GET /runs/{rid}/coverage -----------------------------------------------------------------


def _report(db: Session, run: Run, iset: uuid.UUID, by_type: dict[str, object]) -> CoverageReport:
    row = CoverageReport(
        run_id=run.id, input_set_id=iset, slot_template_version="1", by_type=by_type
    )
    db.add(row)
    db.commit()
    return row


def test_coverage_lists_types_of_the_current_round(
    client: TestClient,
    reviewer_auth: dict[str, str],
    db: Session,
    project: Project,
    users: dict[Role, User],
) -> None:
    run = _run(db, project, users[Role.OPERATOR], "waiting_review")
    rule_id = str(uuid.uuid4())
    _report(db, run, OLD_ISET, {"old_type": {"missing": True}})
    _report(
        db,
        run,
        ISET,
        {
            "mpa": {
                "always_extract": True,
                "labelled_clauses": 2,
                "has_rule": True,
                "missing": False,
                "confirmed_absent": False,
                "slots": [
                    {"slot_key": "mpa.min", "status": "extracted", "rule_version_id": rule_id,
                     "reason": None, "synthetic": False}
                ],
            },
            "cod": {
                "always_extract": False,
                "labelled_clauses": 0,
                "has_rule": False,
                "missing": True,
                "confirmed_absent": True,
                "slots": [
                    {"slot_key": "cod.date", "status": "not_found", "rule_version_id": None,
                     "reason": "no_clause", "synthetic": False}
                ],
            },
        },
    )  # fmt: skip
    body = client.get(f"/v1/runs/{run.id}/coverage", headers=reviewer_auth).json()
    assert body["input_set_id"] == str(ISET)
    assert [t["clause_type"] for t in body["types"]] == ["cod", "mpa"]
    cod, mpa = body["types"]
    assert (cod["missing"], cod["confirmed_absent"], cod["has_rule"]) == (True, True, False)
    assert cod["slots"][0]["reason"] == "no_clause"
    assert mpa["slots"][0]["rule_version_id"] == rule_id and mpa["labelled_clauses"] == 2


def test_coverage_errors(
    client: TestClient,
    auth: dict[str, str],
    db: Session,
    project: Project,
    users: dict[Role, User],
) -> None:
    run = _run(db, project, users[Role.OPERATOR], "waiting_review")
    res = client.get(f"/v1/runs/{run.id}/coverage", headers=auth)
    assert res.status_code == 404 and res.json()["error"]["code"] == "COVERAGE_NOT_FOUND"
    res = client.get(f"/v1/runs/{uuid.uuid4()}/coverage", headers=auth)
    assert res.status_code == 404 and res.json()["error"]["code"] == "RUN_NOT_FOUND"
    assert client.get(f"/v1/runs/{run.id}/coverage").status_code == 401


# --- GET /runs/{rid}/market-snapshots ---------------------------------------------------------


def test_market_snapshots_hide_the_stored_object(
    client: TestClient,
    reviewer_auth: dict[str, str],
    db: Session,
    project: Project,
    users: dict[Role, User],
) -> None:
    run = _run(db, project, users[Role.OPERATOR], "waiting_review")
    other = _run(db, project, users[Role.OPERATOR], "waiting_review", dt.date(2024, 4, 1), 2)
    for target, indicator, key in ((run, "SYSTEM_PRICE", "k1"), (run, "MID", "k2"),
                                   (other, "MID", "k3")):  # fmt: skip
        db.add(
            MarketSnapshot(
                run_id=target.id,
                provider="elexon",
                indicator=indicator,
                period_start=dt.datetime(2025, 4, 1, tzinfo=dt.UTC),
                period_end=dt.datetime(2025, 7, 1, tzinfo=dt.UTC),
                s3_key=f"MOCK_{key}",
                summary={"mean": 61.2},
                fetched_at=dt.datetime(2025, 7, 2, tzinfo=dt.UTC),
                attribution="Contains BMRS data, MOCK attribution",
            )
        )
    db.commit()
    res = client.get(f"/v1/runs/{run.id}/market-snapshots", headers=reviewer_auth)
    body = res.json()
    assert body["total"] == 2 and [i["indicator"] for i in body["items"]] == ["MID", "SYSTEM_PRICE"]
    item = body["items"][0]
    assert item["summary"] == {"mean": 61.2} and item["provider"] == "elexon"
    assert item["attribution"].startswith("Contains BMRS")
    assert "s3_key" not in item and "MOCK_k" not in res.text


def test_market_snapshots_empty_and_errors(
    client: TestClient,
    auth: dict[str, str],
    db: Session,
    project: Project,
    users: dict[Role, User],
) -> None:
    run = _run(db, project, users[Role.OPERATOR], "waiting_review")
    assert client.get(f"/v1/runs/{run.id}/market-snapshots", headers=auth).json() == {
        "items": [], "total": 0
    }  # fmt: skip
    assert client.get(f"/v1/runs/{uuid.uuid4()}/market-snapshots", headers=auth).status_code == 404
    assert client.get(f"/v1/runs/{run.id}/market-snapshots").status_code == 401


def _use_rule(
    db: Session, project: Project, run: Run, slot: str, created: int, **over: object
) -> RuleVersion:
    fields: dict[str, object] = dict(
        project_id=project.id, slot_key=slot, run_id=run.id, input_set_id=ISET,
        metric="availability_pct", comparator=">=", threshold={"value": 0.9},
        formula_id="availability_v1", input_refs=[], evidence_ids=[],
        basis_clause_hashes=[], status="run_approved", author="llm:test",
        created_at=dt.datetime(2026, 1, 1, tzinfo=dt.UTC) + dt.timedelta(minutes=created),
    )  # fmt: skip
    fields.update(over)
    row = RuleVersion(**fields)
    db.add(row)
    db.commit()
    return row


def test_mapping_used_by_lists_newest_rule_versions(
    client: TestClient,
    auth: dict[str, str],
    db: Session,
    project: Project,
    users: dict[Role, User],
) -> None:
    mapping = _mapping(db, project, None)
    run = _run(db, project, users[Role.OPERATOR])
    _use_rule(db, project, run, "b_slot", 0, status="run_approved")
    newest = _use_rule(db, project, run, "b_slot", 5, status="rejected")
    linked = _use_rule(
        db, project, run, "a_slot", 1, metric="net_output_mwh", input_refs=["availability_pct"]
    )
    _use_rule(db, project, run, "c_slot", 2, metric="other_metric", input_refs=["x"])

    other = Project(code="OT", name="Other", language="en", config_key="ot")
    db.add(other)
    db.commit()
    other_run = _run(db, other, users[Role.OPERATOR])
    _use_rule(db, other, other_run, "z_slot", 3)

    body = client.get(f"/v1/mappings/{mapping.id}", headers=auth).json()
    uses = body["used_by"]
    assert [u["slot_key"] for u in uses] == ["a_slot", "b_slot"]
    assert uses[0]["rule_version_id"] == str(linked.id)
    assert uses[1]["rule_version_id"] == str(newest.id)
    assert uses[1]["status"] == "rejected"
    assert uses[1]["threshold"] == {"value": 0.9}
    assert uses[1]["run_id"] == str(run.id) and uses[1]["formula_id"] == "availability_v1"
    assert uses[1]["comparator"] == ">=" and uses[1]["metric"] == "availability_pct"


def test_mapping_used_by_leaves_out_reference_rules_and_carries_approvals(
    client: TestClient,
    auth: dict[str, str],
    db: Session,
    project: Project,
    users: dict[Role, User],
) -> None:
    # D-54: a rule without a formula reads no mapping value; the badge needs the approvals.
    mapping = _mapping(db, project, None)
    run = _run(db, project, users[Role.OPERATOR])
    core = _use_rule(db, project, run, "a_slot", 0, status="pending_approval")
    _use_rule(db, project, run, "ref_slot", 1, formula_id="")
    db.add(
        Approval(
            target_kind="rule", target_id=core.id, approved_by=users[Role.OPERATOR].id,
            scope="long_term", run_id=run.id, basis_clause_hashes=[],
            approved_at=dt.datetime(2026, 1, 2, tzinfo=dt.UTC),
        )
    )  # fmt: skip
    db.commit()
    uses = client.get(f"/v1/mappings/{mapping.id}", headers=auth).json()["used_by"]
    assert [u["slot_key"] for u in uses] == ["a_slot"]
    assert len(uses[0]["approvals"]) == 1


def test_mapping_used_by_is_empty_without_rules(
    client: TestClient, auth: dict[str, str], db: Session, project: Project
) -> None:
    mapping = _mapping(db, project, None)
    assert client.get(f"/v1/mappings/{mapping.id}", headers=auth).json()["used_by"] == []
