import datetime as dt
import json
import os
import uuid
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session

from covlens.db.models.documents import ActualSeries, OutageEvent
from covlens.db.session import make_sync_engine
from covlens.domain.formulas import registry
from covlens.ingest.actuals import (
    ActualsError,
    NaiveTimestampError,
    OutageDocLink,
    SourceMeta,
    is_deductible,
    match_outage_documents,
    outage_id_from_text,
    read_milestones_cod,
    read_outage_csv,
    read_series_csv,
    read_signed_terms,
    save_actual_cod,
    save_contract_cod,
    save_outages,
    save_series,
    to_utc,
)

DEFAULT_TEST_URL = "postgresql+psycopg://covlens:covlens@localhost:5432/covlens_test"
BACKEND_DIR = Path(__file__).resolve().parents[2]
CASES = BACKEND_DIR / "tests" / "fixtures" / "cases"

# MOCK_vl_outage_log.csv, built here from CASE-2 (UTC, MWh).
MOCK_OUTAGE_CSV = (
    b"outage_id,start,end,energy_mwh\n"
    b"OUT-2025-01,2025-05-19T03:00Z,2025-06-01T16:00Z,455000\n"
    b"OUT-2025-02,2025-08-04T00:00Z,2025-08-25T00:00Z,705600\n"
    b"OUT-2025-03,2025-10-06T00:00Z,2025-12-15T00:00Z,1176000\n"
)


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    eng = make_sync_engine(os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_URL))
    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    with eng.begin() as conn:
        cfg = Config(str(BACKEND_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")
    yield eng
    eng.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    with engine.connect() as conn:
        trans = conn.begin()
        with Session(conn, join_transaction_mode="create_savepoint") as s:
            s.execute(text("DELETE FROM projects"))
            yield s
        trans.rollback()


def make_project(session: Session) -> uuid.UUID:
    return session.execute(
        text("INSERT INTO projects (code, name, language, config_key) "
             "VALUES ('VL','p','en','vl') RETURNING id")
    ).scalar_one()  # fmt: skip


def make_version(
    session: Session, project: uuid.UUID, role: str, title: str, key: str = "k"
) -> uuid.UUID:
    doc = session.execute(
        text("INSERT INTO documents (project_id, role, title) VALUES (:p,:r,:t) RETURNING id"),
        {"p": project, "r": role, "t": title},
    ).scalar_one()  # fmt: skip
    return session.execute(
        text("INSERT INTO document_versions (document_id, version_label, language, is_mock, "
             "redistributable, s3_key, sha256, size, mime) VALUES (:d,'v1','en',true,false,"
             ":k,'h',1,'x') RETURNING id"),
        {"d": doc, "k": key},
    ).scalar_one()  # fmt: skip


def setup_case2(session: Session) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID, uuid.UUID]:
    """Returns project, outage log version, approval version (OUT-02), notice version (OUT-03)."""
    project = make_project(session)
    log = make_version(session, project, "actuals", "MOCK_vl_outage_log.csv")
    approval = make_version(
        session, project, "approval", "MOCK_vl_allowed_outage_specification_OUT-2025-02.pdf"
    )
    notice = make_version(session, project, "notice", "MOCK_vl_outage_notification_OUT-2025-03.pdf")
    save_outages(session, log, read_outage_csv(MOCK_OUTAGE_CSV))
    return project, log, approval, notice


# --- normalization ----------------------------------------------------------------------


def test_offset_timestamp_is_converted_to_utc() -> None:
    assert to_utc("2025-07-01T12:00:00+01:00") == dt.datetime(2025, 7, 1, 11, 0, tzinfo=dt.UTC)
    assert to_utc("2025-05-19T03:00Z") == dt.datetime(2025, 5, 19, 3, 0, tzinfo=dt.UTC)


def test_naive_local_time_uses_stated_zone_with_dst() -> None:
    summer = to_utc("2025-07-01 12:00", "Europe/London")
    winter = to_utc("2025-01-01 12:00", "Europe/London")
    assert summer == dt.datetime(2025, 7, 1, 11, 0, tzinfo=dt.UTC)
    assert winter == dt.datetime(2025, 1, 1, 12, 0, tzinfo=dt.UTC)


def test_naive_time_without_zone_is_an_error() -> None:
    with pytest.raises(NaiveTimestampError):
        to_utc("2025-07-01 12:00")
    csv = b"outage_id,start,end,energy_mwh\nOUT-2025-01,2025-07-01 00:00,2025-07-02 00:00,10\n"
    with pytest.raises(NaiveTimestampError):
        read_outage_csv(csv)


def test_ambiguous_and_nonexistent_local_times_are_errors() -> None:
    with pytest.raises(ActualsError, match="ambiguous"):
        to_utc("2025-10-26 01:30", "Europe/London")
    with pytest.raises(ActualsError, match="nonexistent"):
        to_utc("2025-03-30 01:30", "Europe/London")
    with pytest.raises(ActualsError, match="unknown time zone"):
        to_utc("2025-01-01 01:30", "Mars/Base")


def test_outage_csv_units_and_local_zone() -> None:
    csv = (
        b"outage_id,start,end,energy_kwh\n"
        b'OUT-2025-09,2025-07-01 00:00,2025-07-02 00:00,"1,500,000"\n'
    )
    (row,) = read_outage_csv(csv, SourceMeta(source_tz="Europe/London"))
    assert row.start_ts == dt.datetime(2025, 6, 30, 23, 0, tzinfo=dt.UTC)
    assert row.energy_mwh == Decimal(1500)


def test_outage_energy_from_mw_and_duration() -> None:
    csv = (
        b"outage_id,start,end,unavailable_mw\n"
        b"OUT-2025-02,2025-08-04T00:00Z,2025-08-25T00:00Z,1400\n"
    )
    (row,) = read_outage_csv(csv)
    assert row.energy_mwh == Decimal(705600)


def test_outage_csv_rejects_bad_input() -> None:
    with pytest.raises(ActualsError, match="missing energy"):
        read_outage_csv(b"outage_id,start,end\nOUT-2025-01,2025-01-01T00:00Z,2025-01-02T00:00Z\n")
    with pytest.raises(ActualsError, match="before it starts"):
        read_outage_csv(
            b"outage_id,start,end,energy_mwh\nOUT-2025-01,2025-01-02T00:00Z,2025-01-01T00:00Z,1\n"
        )
    with pytest.raises(ActualsError, match="duplicate"):
        read_outage_csv(MOCK_OUTAGE_CSV + MOCK_OUTAGE_CSV.split(b"\n", 1)[1])


def test_series_csv_normalizes_units_and_stays_idempotent(session: Session) -> None:
    csv = (
        b"ts,generation_gwh,downtime_hours,availability_pct\n"
        b"2025-07-01T00:00+01:00,1.5,12,95.5\n"
        b"2025-07-02T00:00+01:00,,24,\n"
    )
    points = read_series_csv(csv)
    by = {(p.metric, p.source_row): p for p in points}
    assert by[("generation", 1)].value == Decimal("1500.0")
    assert by[("generation", 1)].unit == "MWh"
    assert by[("downtime", 1)].value == Decimal(12) / Decimal(24)
    assert by[("downtime", 1)].unit == "days"
    assert by[("availability_pct", 1)].unit == ""
    assert by[("generation", 2)].value is None
    assert by[("generation", 1)].ts == dt.datetime(2025, 6, 30, 23, 0, tzinfo=dt.UTC)

    project = make_project(session)
    version = make_version(session, project, "actuals", "MOCK_report.csv")
    save_series(session, version, points)
    save_series(session, version, points)
    rows = session.scalars(
        select(ActualSeries).where(ActualSeries.document_version_id == version)
    ).all()
    assert len(rows) == len(points) == 6
    missing = [r for r in rows if r.value is None]
    assert all(r.flags["missing"] for r in missing)


# --- CASE-2 outage pairing --------------------------------------------------------------


def test_outage_id_from_text() -> None:
    assert outage_id_from_text("MOCK_x_OUT-2025-02.pdf") == "OUT-2025-02"
    assert outage_id_from_text("no id here") is None
    assert outage_id_from_text("OUT-2025-01 and OUT-2025-02") is None


def test_save_outages_is_idempotent(session: Session) -> None:
    project, log, _, _ = setup_case2(session)
    save_outages(session, log, read_outage_csv(MOCK_OUTAGE_CSV))
    assert (
        len(
            session.scalars(select(OutageEvent).where(OutageEvent.document_version_id == log)).all()
        )
        == 3
    )
    assert project


def test_case2_pairing_and_deduction_matches_golden(session: Session) -> None:
    case = json.loads((CASES / "case2_viking_availability.json").read_text())
    project, log, approval, notice = setup_case2(session)
    result = match_outage_documents(session, project, log)
    assert result.approval == {"OUT-2025-02": approval}
    assert result.notice == {"OUT-2025-03": notice}

    events = {e.outage_id: e for e in session.scalars(select(OutageEvent))}
    assert is_deductible(events["OUT-2025-02"])
    assert not is_deductible(events["OUT-2025-03"])  # notice only
    assert events["OUT-2025-03"].notice_doc_version_id == notice
    assert not is_deductible(events["OUT-2025-01"])

    for o in case["outages"]:  # CSV and CASE JSON agree
        assert events[o["outage_id"]].energy_mwh == Decimal(o["outage_mwh"])
        assert events[o["outage_id"]].start_ts.strftime("%Y-%m-%dT%H:%MZ") == o["start_utc"]

    total = sum((e.energy_mwh for e in events.values() if e.energy_mwh), Decimal(0))
    deducted = sum(
        (e.energy_mwh for e in events.values() if e.energy_mwh and is_deductible(e)), Decimal(0)
    )
    assert total == Decimal(case["expected"]["total_outage_mwh"]) == Decimal(2336600)
    assert deducted == Decimal(case["expected"]["allowed_outage_deducted_mwh"]) == Decimal(705600)

    calc = registry.calc(
        "vl.availability",
        1,
        {
            "rated_capacity_mw": 1400,
            "hours_in_relevant_year": 8766,
            "outages": [
                {"outage_id": e.outage_id, "outage_mwh": e.energy_mwh, "deducted": is_deductible(e)}
                for e in events.values()
            ],
        },
    )
    assert calc.result["availability_pct"] == Decimal("86.71")
    assert calc.intermediates["sum_io_mwh"] == Decimal(1631000)
    assert calc.result["actual_availability_mwh"] == Decimal(10641400)


def test_notice_never_makes_an_outage_deductible(session: Session) -> None:
    project = make_project(session)
    log = make_version(session, project, "actuals", "MOCK_log.csv")
    make_version(session, project, "notice", "MOCK_notice_OUT-2025-03.pdf")
    save_outages(session, log, read_outage_csv(MOCK_OUTAGE_CSV))
    match_outage_documents(session, project, log)
    event = session.scalars(select(OutageEvent).where(OutageEvent.outage_id == "OUT-2025-03")).one()
    assert event.notice_doc_version_id is not None
    assert not is_deductible(event)


def test_file_name_in_s3_key_is_also_matched(session: Session) -> None:
    project = make_project(session)
    log = make_version(session, project, "actuals", "MOCK_log.csv")
    approval = make_version(
        session, project, "approval", "Specification", key="uploads/ab/MOCK_spec_OUT-2025-01.pdf"
    )
    save_outages(session, log, read_outage_csv(MOCK_OUTAGE_CSV))
    assert match_outage_documents(session, project, log).approval == {"OUT-2025-01": approval}


def test_manual_link_covers_title_without_id_and_wins(session: Session) -> None:
    project = make_project(session)
    log = make_version(session, project, "actuals", "MOCK_log.csv")
    named = make_version(session, project, "approval", "MOCK_spec_OUT-2025-02.pdf")
    other = make_version(session, project, "approval", "MOCK_spec_scan.pdf")
    save_outages(session, log, read_outage_csv(MOCK_OUTAGE_CSV))
    link = OutageDocLink(outage_id="OUT-2025-02", document_version_id=other)
    result = match_outage_documents(session, project, log, [link])
    assert result.approval == {"OUT-2025-02": other}
    assert named != other


def test_two_name_matches_need_a_person(session: Session) -> None:
    project = make_project(session)
    log = make_version(session, project, "actuals", "MOCK_log.csv")
    make_version(session, project, "approval", "MOCK_a_OUT-2025-02.pdf")
    make_version(session, project, "approval", "MOCK_b_OUT-2025-02.pdf")
    save_outages(session, log, read_outage_csv(MOCK_OUTAGE_CSV))
    with pytest.raises(ActualsError, match="link one"):
        match_outage_documents(session, project, log)


def test_manual_link_rejects_wrong_role_and_unknown_outage(session: Session) -> None:
    project, log, _, _ = setup_case2(session)
    contract = make_version(session, project, "contract", "MOCK_c.pdf")
    with pytest.raises(ActualsError, match="role"):
        match_outage_documents(
            session,
            project,
            log,
            [OutageDocLink(outage_id="OUT-2025-01", document_version_id=contract)],
        )
    with pytest.raises(ActualsError, match="unknown outage"):
        match_outage_documents(
            session,
            project,
            log,
            [OutageDocLink(outage_id="OUT-2099-01", document_version_id=contract)],
        )


def test_resave_keeps_links(session: Session) -> None:
    project, log, approval, _ = setup_case2(session)
    match_outage_documents(session, project, log)
    save_outages(session, log, read_outage_csv(MOCK_OUTAGE_CSV))
    event = session.scalars(select(OutageEvent).where(OutageEvent.outage_id == "OUT-2025-02")).one()
    assert event.approval_doc_version_id == approval


# --- CASE-3 COD ---------------------------------------------------------------------------


def test_case3_cod_from_signed_terms_and_certificate(session: Session) -> None:
    case = json.loads((CASES / "case3_atsolar_cod.json").read_text())
    terms = read_signed_terms(json.dumps({"contract_cod": "2019-06-30", "note": "MOCK"}))
    assert terms.contract_cod == dt.date.fromisoformat(case["expected"]["contract_cod"])

    project = make_project(session)
    terms_v = make_version(session, project, "signed_terms", "MOCK_at_signed_ppa_terms.json")
    cert_v = make_version(session, project, "actuals", "MOCK_at_dictamen.pdf")
    contract_row = save_contract_cod(session, terms_v, terms)
    actual_row = save_actual_cod(session, cert_v, dt.date(2019, 11, 29), f"doc:{cert_v}:p1")
    assert contract_row.flags["evidence_id"] == f"doc:{terms_v}"
    assert actual_row.flags["evidence_id"] == f"doc:{cert_v}:p1"

    calc = registry.calc(
        "at.cod_delay_days",
        1,
        {
            "contract_cod": dt.date.fromisoformat(contract_row.flags["date"]),
            "actual_cod": dt.date.fromisoformat(actual_row.flags["date"]),
        },
    )
    assert calc.result["delay_days"] == Decimal(case["expected"]["delay_days"]) == Decimal(152)


def test_signed_terms_errors_and_evidence_required(session: Session) -> None:
    with pytest.raises(ActualsError):
        read_signed_terms("not json")
    with pytest.raises(ActualsError, match="contract_cod"):
        read_signed_terms({"contract_cod": "someday"})
    with pytest.raises(ActualsError, match="contract_cod"):
        read_signed_terms({})
    project = make_project(session)
    v = make_version(session, project, "actuals", "MOCK_cert.pdf")
    with pytest.raises(ActualsError, match="evidence_id"):
        save_actual_cod(session, v, dt.date(2019, 11, 29), " ")


def test_cod_save_is_idempotent(session: Session) -> None:
    project = make_project(session)
    v = make_version(session, project, "actuals", "MOCK_cert.pdf")
    save_actual_cod(session, v, dt.date(2019, 11, 29), "doc:x")
    save_actual_cod(session, v, dt.date(2019, 11, 30), "doc:x")
    rows = session.scalars(select(ActualSeries).where(ActualSeries.document_version_id == v)).all()
    assert [r.flags["date"] for r in rows] == ["2019-11-30"]


# --- demo input formats (MOCK) ----------------------------------------------------------

MILESTONES = (
    "milestone,planned_date,actual_date,note,mock\n"
    "Construction start,2018-01-15,2018-01-20,,True\n"
    "Module installation complete,2019-03-01,2019-03-10,,True\n"
    "Interconnection works complete,2019-05-01,2019-05-20,,True\n"
    "First energisation / start of tests,2019-06-01,2019-09-15,,True\n"
    "Commercial operation (dictamen tecnico),2019-06-30,2019-11-29,,True\n"
)
OPERATOR_REPORT = (
    b"relevant_year,period_start,as_of,max_possible_availability_mwh,total_outage_mwh,"
    b"allowed_outage_mwh,exceptional_event_mwh,sum_io_mwh,"
    b"actual_availability_if_no_further_outage_mwh,status,mock\n"
    b"2025-26,2025-04-01,2025-12-15,12272400,2337600,705600,0,1632000,10640400,"
    b"MOCK provisional report,true\n"
)


def test_signed_terms_reads_fecha_operacion_comercial() -> None:
    wrapped = {
        "mock": True,
        "contract_id": "MOCK",
        "fecha_operacion_comercial": {"value": "2019-06-30", "mock": True, "note": "x"},
        "plants": [{"name": "P", "mw": 1}],
        "clause_map": {"7.1(a)": "x"},
    }
    terms = read_signed_terms(wrapped)
    assert terms.contract_cod == dt.date(2019, 6, 30)
    assert terms.source_key == "fecha_operacion_comercial"
    assert read_signed_terms({"contract_cod": {"value": "2019-06-30"}}).source_key == "contract_cod"
    same = {"contract_cod": "2019-06-30", "fecha_operacion_comercial": {"value": "2019-06-30"}}
    assert read_signed_terms(same).contract_cod == dt.date(2019, 6, 30)


def test_signed_terms_disagreeing_cod_keys_are_an_error() -> None:
    both = {"contract_cod": "2019-06-30", "fecha_operacion_comercial": {"value": "2019-07-01"}}
    with pytest.raises(ActualsError, match="disagree"):
        read_signed_terms(both)
    with pytest.raises(ActualsError):
        read_signed_terms({"fecha_operacion_comercial": {"value": None}})


def test_milestones_give_the_commercial_operation_actual_date() -> None:
    got = read_milestones_cod(MILESTONES.encode())
    assert (got.actual_date, got.source_row) == (dt.date(2019, 11, 29), 5)
    spanish = "milestone,actual_date\nOperación comercial,2019-11-29\nObra,2018-01-20\n"
    assert read_milestones_cod(spanish.encode()).source_row == 1


def test_milestones_empty_actual_date_is_no_cod() -> None:
    csv = "milestone,actual_date\nCommercial operation,\n"
    assert read_milestones_cod(csv.encode()).actual_date is None


def test_milestones_need_exactly_one_commercial_operation_row() -> None:
    none = "milestone,actual_date\nConstruction start,2018-01-20\n"
    two = "milestone,actual_date\nCommercial operation,2019-11-29\nCOD,2019-12-01\n"
    for csv in (none, two):
        with pytest.raises(ActualsError, match="commercial operation"):
            read_milestones_cod(csv.encode())
    with pytest.raises(ActualsError, match="actual_date"):
        read_milestones_cod(b"milestone,planned_date\nCommercial operation,2019-11-29\n")


def test_operator_report_is_series_without_label_columns() -> None:
    points = read_series_csv(OPERATOR_REPORT)
    by = {p.metric: p for p in points}
    assert set(by) == {
        "max_possible_availability",
        "total_outage",
        "allowed_outage",
        "exceptional_event",
        "sum_io",
        "actual_availability_if_no_further_outage",
    }
    assert by["max_possible_availability"].value == Decimal(12272400)
    assert all(p.unit == "MWh" for p in points)
    assert all(p.ts == dt.datetime(2025, 12, 15, tzinfo=dt.UTC) for p in points)
    # No overlap with the metrics the code computes from the outage log (04 §2.2).
    assert not {"total_outage_mwh", "deducted_outage_mwh", "availability_pct"} & set(by)
