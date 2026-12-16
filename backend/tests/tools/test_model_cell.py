import datetime as dt
import io
import os
import uuid
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from openpyxl import Workbook  # type: ignore[import-untyped]
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session

from covlens.db.models.documents import CellMapping, ModelCell
from covlens.db.session import make_sync_engine
from covlens.ingest.model import read_workbook, save_model_cells
from covlens.ingest.model_mapping import save_proposed_mapping
from covlens.tools.model_cell import CellAvailability, UnknownMetricError, get_model_cell


def workbook_bytes(project: str) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Assumptions"
    if project == "VL":
        ws["B8"] = "Availability assumption"
        ws["C8"] = 0.95
        ws["C8"].number_format = "0.0%"
    else:
        ws["B6"] = "Planned COD"
        ws["C6"] = dt.datetime(2019, 6, 30)
        ws["C6"].number_format = "yyyy-mm-dd"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


DEFAULT_TEST_URL = "postgresql+psycopg://covlens:covlens@localhost:5432/covlens_test"
BACKEND_DIR = Path(__file__).resolve().parents[2]


def _prepare_schema(eng: Engine) -> None:
    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    with eng.begin() as conn:
        cfg = Config(str(BACKEND_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    eng = make_sync_engine(os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_URL))
    _prepare_schema(eng)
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


def setup_run(
    session: Session, project: str, *, with_model: bool = True, label: str = "v1"
) -> tuple[uuid.UUID, uuid.UUID | None]:
    """Returns (input_set_id, model version id). Cells are stored from a mock workbook."""
    pid = session.execute(
        text("INSERT INTO projects (code, name, language, config_key) "
             "VALUES (:c,'p','en',:k) RETURNING id"),
        {"c": project, "k": project.lower()},
    ).scalar_one()  # fmt: skip
    uid = session.execute(
        text("INSERT INTO users (email, password_hash, role, display_name) "
             "VALUES ('u@x.test','h','operator','u') RETURNING id")
    ).scalar_one()  # fmt: skip
    run = session.execute(
        text("INSERT INTO runs (project_id, run_no, period_start, period_end, tz, "
             "reference_date, status, missing, requested_by) VALUES (:p,'R1',"
             "'2026-01-01','2026-03-31','UTC','2026-03-31','queued','{}',:u) RETURNING id"),
        {"p": pid, "u": uid},
    ).scalar_one()  # fmt: skip
    input_set = uuid.uuid4()
    vid: uuid.UUID | None = None
    if with_model:
        doc = session.execute(
            text("INSERT INTO documents (project_id, role, title) VALUES (:p,'model','MOCK_m') "
                 "RETURNING id"),
            {"p": pid},
        ).scalar_one()  # fmt: skip
        vid = session.execute(
            text("INSERT INTO document_versions (document_id, version_label, language, is_mock, "
                 "redistributable, s3_key, sha256, size, mime) VALUES (:d,:l,'en',true,false,"
                 "'k','h',1,'x') RETURNING id"),
            {"d": doc, "l": label},
        ).scalar_one()  # fmt: skip
        save_model_cells(session, vid, read_workbook(workbook_bytes(project)).cells)
        session.execute(
            text("INSERT INTO run_inputs (run_id, input_set_id, role, document_version_id, "
                 "sha256, s3_key) VALUES (:r,:i,'model',:v,'h','k')"),
            {"r": run, "i": input_set, "v": vid},
        )  # fmt: skip
    else:
        doc = session.execute(
            text("INSERT INTO documents (project_id, role, title) VALUES (:p,'actuals','MOCK_a') "
                 "RETURNING id"),
            {"p": pid},
        ).scalar_one()  # fmt: skip
        other = session.execute(
            text("INSERT INTO document_versions (document_id, version_label, language, is_mock, "
                 "redistributable, s3_key, sha256, size, mime) VALUES (:d,'v1','en',true,false,"
                 "'k','h',1,'x') RETURNING id"),
            {"d": doc},
        ).scalar_one()  # fmt: skip
        session.execute(
            text("INSERT INTO run_inputs (run_id, input_set_id, role, document_version_id, "
                 "sha256, s3_key) VALUES (:r,:i,'actuals',:v,'h','k')"),
            {"r": run, "i": input_set, "v": other},
        )  # fmt: skip
    session.flush()
    return input_set, vid


def map_cell(session: Session, project: str, metric: str, vid: uuid.UUID, addr: str) -> CellMapping:
    cell = session.scalars(
        select(ModelCell).where(ModelCell.document_version_id == vid, ModelCell.cell == addr)
    ).one()
    return save_proposed_mapping(session, project, metric, cell.id)


def test_approved_vl_mapping_returns_value_cell_and_version(session: Session) -> None:
    input_set, vid = setup_run(session, "VL")
    assert vid is not None
    mapping = map_cell(session, "VL", "availability_pct", vid, "C8")
    mapping.status = "approved"
    session.flush()
    got = get_model_cell(session, input_set, "availability_pct")
    assert got.availability is CellAvailability.OK
    assert got.value == Decimal("0.95")
    assert (got.sheet, got.cell) == ("Assumptions", "C8")
    assert got.unit == "ratio"
    assert got.document_version_id == vid
    assert got.version_label == "v1"
    assert got.mapping_status == "approved"
    assert got.definition_note is not None


def test_run_approved_mapping_is_accepted(session: Session) -> None:
    input_set, vid = setup_run(session, "VL")
    assert vid is not None
    map_cell(session, "VL", "availability_pct", vid, "C8").status = "run_approved"
    session.flush()
    got = get_model_cell(session, input_set, "availability_pct")
    assert got.availability is CellAvailability.OK
    assert got.mapping_status == "run_approved"


def test_proposed_mapping_gives_its_value_marked_pending(session: Session) -> None:
    """D-43 (1): the first run judges on the proposal and says so."""
    input_set, vid = setup_run(session, "VL")
    assert vid is not None
    map_cell(session, "VL", "availability_pct", vid, "C8")
    got = get_model_cell(session, input_set, "availability_pct")
    assert got.availability is CellAvailability.OK
    assert got.value == Decimal("0.95")
    assert got.mapping_status == "proposed"
    assert got.pending_approval is True
    assert got.version_label == "v1"


def test_approved_mapping_is_not_pending(session: Session) -> None:
    input_set, vid = setup_run(session, "VL")
    assert vid is not None
    map_cell(session, "VL", "availability_pct", vid, "C8").status = "approved"
    session.flush()
    assert get_model_cell(session, input_set, "availability_pct").pending_approval is False


def test_rejected_mapping_gives_no_value(session: Session) -> None:
    """Only a rejected (or withdrawn) mapping stays `not_approved` (D-43 (1))."""
    input_set, vid = setup_run(session, "VL")
    assert vid is not None
    mapping = map_cell(session, "VL", "availability_pct", vid, "C8")
    session.execute(
        text("INSERT INTO review_requests (run_id, input_set_id, kind, target_id, why, status) "
             "SELECT run_id, :i, 'mapping', :m, 'pending_approval', 'rejected' FROM run_inputs "
             "WHERE input_set_id = :i LIMIT 1"),
        {"i": input_set, "m": mapping.id},
    )  # fmt: skip
    got = get_model_cell(session, input_set, "availability_pct")
    assert got.availability is CellAvailability.NOT_APPROVED
    assert got.value is None
    assert got.mapping_status == "proposed"
    assert got.pending_approval is False


def test_missing_mapping_and_missing_model(session: Session) -> None:
    input_set, _ = setup_run(session, "VL")
    got = get_model_cell(session, input_set, "availability_pct")
    assert got.availability is CellAvailability.NO_MAPPING
    assert got.value is None


def test_no_model_document_in_input_set(session: Session) -> None:
    input_set, _ = setup_run(session, "VL", with_model=False)
    got = get_model_cell(session, input_set, "availability_pct")
    assert got.availability is CellAvailability.NO_MODEL_DOCUMENT


def test_at_cod_is_a_date(session: Session) -> None:
    input_set, vid = setup_run(session, "AT")
    assert vid is not None
    map_cell(session, "AT", "planned_cod", vid, "C6").status = "approved"
    session.flush()
    got = get_model_cell(session, input_set, "planned_cod")
    assert got.value == dt.date(2019, 6, 30)
    assert got.unit == "date"


def test_unknown_metric_and_input_set(session: Session) -> None:
    input_set, _ = setup_run(session, "VL")
    with pytest.raises(UnknownMetricError):
        get_model_cell(session, input_set, "planned_cod")
    with pytest.raises(LookupError):
        get_model_cell(session, uuid.uuid4(), "availability_pct")
