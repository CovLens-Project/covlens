import datetime as dt
import os
import uuid
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from covlens.db.session import make_sync_engine
from covlens.domain.formulas import registry
from covlens.ingest.actuals import (
    SourceMeta,
    match_outage_documents,
    read_outage_csv,
    read_series_csv,
    read_signed_terms,
    save_actual_cod,
    save_contract_cod,
    save_outages,
    save_series,
)
from covlens.tools.actuals import (
    ActualValue,
    Period,
    outage_summary,
    query_actuals,
)

DEFAULT_TEST_URL = "postgresql+psycopg://covlens:covlens@localhost:5432/covlens_test"
BACKEND_DIR = Path(__file__).resolve().parents[2]
YEAR = Period(start=dt.date(2025, 4, 1), end=dt.date(2026, 3, 31))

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


class Env:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.project = session.execute(
            text("INSERT INTO projects (code, name, language, config_key) "
                 "VALUES ('VL','p','en','vl') RETURNING id")
        ).scalar_one()  # fmt: skip
        user = session.execute(
            text("INSERT INTO users (email, password_hash, role, display_name) "
                 "VALUES ('u@x.test','h','operator','u') RETURNING id")
        ).scalar_one()  # fmt: skip
        self.run = session.execute(
            text("INSERT INTO runs (project_id, run_no, period_start, period_end, tz, "
                 "reference_date, status, missing, requested_by) VALUES (:p,'R1',"
                 "'2025-04-01','2026-03-31','UTC','2025-12-31','queued','{}',:u) RETURNING id"),
            {"p": self.project, "u": user},
        ).scalar_one()  # fmt: skip
        self.input_set = uuid.uuid4()

    def version(self, role: str, title: str, *, pin_as: str | None = None) -> uuid.UUID:
        s = self.session
        doc = s.execute(
            text("INSERT INTO documents (project_id, role, title) VALUES (:p,:r,:t) RETURNING id"),
            {"p": self.project, "r": role, "t": title},
        ).scalar_one()  # fmt: skip
        vid = s.execute(
            text("INSERT INTO document_versions (document_id, version_label, language, is_mock, "
                 "redistributable, s3_key, sha256, size, mime) VALUES (:d,'v1','en',true,false,"
                 "'k','h',1,'x') RETURNING id"),
            {"d": doc},
        ).scalar_one()  # fmt: skip
        if pin_as:
            s.execute(
                text("INSERT INTO run_inputs (run_id, input_set_id, role, document_version_id, "
                     "sha256, s3_key) VALUES (:r,:i,:role,:v,'h','k')"),
                {"r": self.run, "i": self.input_set, "role": pin_as, "v": vid},
            )  # fmt: skip
        return vid


def case2(session: Session, pin_approval: str | None = "approval") -> Env:
    env = Env(session)
    log = env.version("actuals", "MOCK_vl_outage_log.csv", pin_as="actuals")
    env.version(
        "approval", "MOCK_vl_allowed_outage_specification_OUT-2025-02.pdf", pin_as=pin_approval
    )
    env.version("notice", "MOCK_vl_outage_notification_OUT-2025-03.pdf", pin_as="notice")
    save_outages(session, log, read_outage_csv(MOCK_OUTAGE_CSV))
    match_outage_documents(session, env.project, log)
    return env


def test_outage_summary_feeds_the_availability_formula(session: Session) -> None:
    env = case2(session)
    summary = outage_summary(session, env.input_set, YEAR)
    assert summary.total_outage_mwh == Decimal(2336600)
    assert summary.deducted_outage_mwh == Decimal(705600)
    assert summary.unapproved_outage_ids == ["OUT-2025-01", "OUT-2025-03"]
    assert summary.notice_only_outage_ids == ["OUT-2025-03"]
    assert len(summary.source_row_ids) == 3

    calc = registry.calc(
        "vl.availability",
        1,
        {
            "rated_capacity_mw": 1400,
            "hours_in_relevant_year": 8766,
            "outages": [o.model_dump() for o in summary.outages],
        },
    )
    assert calc.result["availability_pct"] == Decimal("86.71")
    assert calc.intermediates["sum_io_mwh"] == Decimal(1631000)

    assert calc.result["actual_availability_mwh"] == Decimal(10641400)


def test_query_outage_metrics_with_source_rows(session: Session) -> None:
    env = case2(session)
    total = query_actuals(session, env.input_set, "total_outage_mwh", YEAR)
    deducted = query_actuals(session, env.input_set, "deducted_outage_mwh", YEAR)
    assert (total.value, total.unit, total.missing) == (Decimal(2336600), "MWh", False)
    assert deducted.value == Decimal(705600)
    assert len(total.source_row_ids) == 3
    assert len(total.document_version_ids) == 1


def test_period_limits_outages(session: Session) -> None:
    env = case2(session)
    q = Period(start=dt.date(2025, 8, 1), end=dt.date(2025, 8, 31))
    got = query_actuals(session, env.input_set, "total_outage_mwh", q)
    assert got.value == Decimal(705600)
    empty = query_actuals(
        session,
        env.input_set,
        "total_outage_mwh",
        Period(start=dt.date(2024, 1, 1), end=dt.date(2024, 1, 31)),
    )
    assert empty.missing and empty.value is None and empty.source_row_ids == []


def test_unknown_energy_is_missing_not_zero(session: Session) -> None:
    env = Env(session)
    log = env.version("actuals", "MOCK_log.csv", pin_as="actuals")
    csv = b"outage_id,start,end,energy_mwh\nOUT-2025-01,2025-05-19T03:00Z,2025-06-01T16:00Z,\n"
    save_outages(session, log, read_outage_csv(csv))
    got = query_actuals(session, env.input_set, "total_outage_mwh", YEAR)
    assert got.missing and got.value is None
    assert len(got.source_row_ids) == 1


def test_other_input_sets_are_not_read(session: Session) -> None:
    case2(session)
    with pytest.raises(LookupError):
        query_actuals(session, uuid.uuid4(), "total_outage_mwh", YEAR)


def test_series_sum_for_energy_and_last_for_ratio(session: Session) -> None:
    env = Env(session)
    v = env.version("actuals", "MOCK_report.csv", pin_as="actuals")
    csv = (
        b"ts,generation_gwh,availability_pct\n"
        b"2025-07-01T00:00Z,1,95\n2025-07-02T00:00Z,2,96\n2025-08-01T00:00Z,4,90\n"
    )
    save_series(session, v, read_series_csv(csv, SourceMeta()))
    july = Period(start=dt.date(2025, 7, 1), end=dt.date(2025, 7, 31))
    gen = query_actuals(session, env.input_set, "generation", july)
    assert (gen.value, gen.unit) == (Decimal(3000), "MWh")
    assert len(gen.source_row_ids) == 2
    pct = query_actuals(session, env.input_set, "availability_pct", july)
    assert pct.value == Decimal(96)


def test_missing_metric_and_blank_values(session: Session) -> None:
    env = Env(session)
    v = env.version("actuals", "MOCK_report.csv", pin_as="actuals")
    nothing = query_actuals(session, env.input_set, "generation", YEAR)
    assert nothing == ActualValue(metric="generation", missing=True)
    save_series(session, v, read_series_csv(b"ts,generation_mwh\n2025-07-01T00:00Z,\n"))
    blank = query_actuals(session, env.input_set, "generation", YEAR)
    assert blank.missing and blank.value is None and len(blank.source_row_ids) == 1


def test_case3_cod_values_and_delay(session: Session) -> None:
    env = Env(session)
    terms_v = env.version("signed_terms", "MOCK_at_signed_ppa_terms.json", pin_as="signed_terms")
    cert_v = env.version("actuals", "MOCK_at_dictamen.pdf", pin_as="actuals")
    save_contract_cod(session, terms_v, read_signed_terms({"contract_cod": "2019-06-30"}))
    save_actual_cod(session, cert_v, dt.date(2019, 11, 29), f"doc:{cert_v}:p1")
    period = Period(start=dt.date(2019, 10, 1), end=dt.date(2019, 12, 31))
    contract = query_actuals(session, env.input_set, "contract_cod", period)
    actual = query_actuals(session, env.input_set, "actual_cod", period)
    assert contract.value == dt.date(2019, 6, 30)
    assert actual.value == dt.date(2019, 11, 29)
    assert actual.document_version_ids == [cert_v] and len(actual.source_row_ids) == 1
    assert isinstance(contract.value, dt.date) and isinstance(actual.value, dt.date)
    calc = registry.calc(
        "at.cod_delay_days", 1, {"contract_cod": contract.value, "actual_cod": actual.value}
    )
    assert calc.result["delay_days"] == Decimal(152)


def test_missing_actual_cod_is_reported(session: Session) -> None:
    env = Env(session)
    terms_v = env.version("signed_terms", "MOCK_terms.json", pin_as="signed_terms")
    save_contract_cod(session, terms_v, read_signed_terms({"contract_cod": "2019-06-30"}))
    period = Period(start=dt.date(2019, 10, 1), end=dt.date(2019, 12, 31))
    got = query_actuals(session, env.input_set, "actual_cod", period)
    assert got.missing and got.value is None


def test_conflicting_cod_dates_are_missing(session: Session) -> None:
    env = Env(session)
    a = env.version("actuals", "MOCK_cert_a.pdf", pin_as="actuals")
    b = env.version("actuals", "MOCK_cert_b.pdf", pin_as="actuals")
    save_actual_cod(session, a, dt.date(2019, 11, 29), "doc:a")
    save_actual_cod(session, b, dt.date(2019, 12, 5), "doc:b")
    period = Period(start=dt.date(2019, 10, 1), end=dt.date(2019, 12, 31))
    got = query_actuals(session, env.input_set, "actual_cod", period)
    assert got.missing and got.value is None and len(got.source_row_ids) == 2


def test_period_must_be_ordered() -> None:
    with pytest.raises(ValueError):
        Period(start=dt.date(2025, 2, 1), end=dt.date(2025, 1, 1))


def test_an_approval_left_out_of_the_input_set_allows_no_deduction(session: Session) -> None:
    env = case2(session, pin_approval=None)
    summary = outage_summary(session, env.input_set, YEAR)
    assert summary.deducted_outage_mwh == Decimal(0)
    assert summary.unapproved_outage_ids == ["OUT-2025-01", "OUT-2025-02", "OUT-2025-03"]
    assert summary.notice_only_outage_ids == ["OUT-2025-03"]
