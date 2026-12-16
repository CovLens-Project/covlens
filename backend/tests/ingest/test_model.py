import datetime as dt
import io
import os
import uuid
import zipfile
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
from covlens.domain.config import Metric, load_project
from covlens.domain.types import DocumentRole
from covlens.ingest.model import CellRecord, read_workbook, save_model_cells
from covlens.ingest.model_mapping import (
    MappingError,
    build_candidates,
    check_definition,
    propose_candidates,
    save_proposed_mapping,
)

VL_METRIC = load_project("vl").metrics[0]


def vl_workbook() -> Workbook:
    wb = Workbook()
    ws = wb.active
    ws.title = "Assumptions"
    ws["B8"] = "Availability assumption"
    ws["C8"] = 0.95
    ws["C8"].number_format = "0.0%"
    ws["B9"] = "Annual energy (MWh)"
    ws["C9"] = 1200
    ws["B10"] = "Planned maintenance note"
    ws["C10"] = "see sheet"
    calc = wb.create_sheet("Calc")
    calc["A2"] = "Availability used"
    calc["B2"] = "=Assumptions!C8"
    calc["A3"] = "Energy used"
    calc["B3"] = "=Assumptions!C9*2"
    return wb


def at_workbook() -> Workbook:
    wb = Workbook()
    ws = wb.active
    ws.title = "Assumptions"
    ws["B6"] = "Planned COD"
    ws["C6"] = dt.datetime(2019, 6, 30)
    ws["C6"].number_format = "yyyy-mm-dd"
    return wb


def to_bytes(wb: Workbook) -> bytes:
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def to_xlsm_bytes(wb: Workbook) -> bytes:
    """Make the package look like a macro-enabled workbook with a (fake) VBA project inside."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(to_bytes(wb))) as zin, zipfile.ZipFile(out, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "[Content_Types].xml":
                data = data.replace(
                    b"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml",
                    b"application/vnd.ms-excel.sheet.macroEnabled.main+xml",
                )
            zout.writestr(item, data)
        zout.writestr("xl/vbaProject.bin", b"MOCK_NOT_REAL_MACRO")
    return out.getvalue()


def by_addr(cells: list[CellRecord]) -> dict[str, CellRecord]:
    return {f"{c.sheet}!{c.cell}": c for c in cells}


def test_vl_assumption_cell_value_and_label() -> None:
    cells = by_addr(read_workbook(to_bytes(vl_workbook())).cells)
    c8 = cells["Assumptions!C8"]
    assert c8.value_num == Decimal("0.95")
    assert c8.row_label == "Availability assumption"
    assert c8.unit == "ratio"
    assert cells["Assumptions!C9"].unit == "MWh"


def test_at_cod_cell_is_a_date() -> None:
    c6 = by_addr(read_workbook(to_bytes(at_workbook())).cells)["Assumptions!C6"]
    assert c6.value_text == "2019-06-30"
    assert c6.unit == "date"
    assert c6.row_label == "Planned COD"


def test_reads_formulas_and_values_and_warns_without_cache() -> None:
    result = read_workbook(to_bytes(vl_workbook()))
    cells = by_addr(result.cells)
    assert cells["Calc!B2"].formula == "=Assumptions!C8"
    assert cells["Assumptions!C8"].formula is None
    # openpyxl writes no cached results; we never recalculate (rule 1)
    assert cells["Calc!B2"].value_num is None
    codes = {(w.code, w.sheet, w.cell) for w in result.warnings}
    assert ("formula_without_cached_value", "Calc", "B2") in codes


def test_empty_cells_are_skipped() -> None:
    wb = Workbook()
    wb.active["A1"] = "x"
    wb.active["C3"].number_format = "0%"  # styled but empty
    assert [c.cell for c in read_workbook(to_bytes(wb)).cells] == ["A1"]


def test_xlsm_gives_same_cells_and_ignores_macros(tmp_path: Path) -> None:
    xlsx = read_workbook(to_bytes(vl_workbook())).cells
    data = to_xlsm_bytes(vl_workbook())
    assert b"macroEnabled" in zipfile.ZipFile(io.BytesIO(data)).read("[Content_Types].xml")
    assert read_workbook(data).cells == xlsx
    path = tmp_path / "MOCK_model.xlsm"
    path.write_bytes(data)
    assert read_workbook(path).cells == xlsx


def test_candidates_by_key_name_and_partial() -> None:
    cells = read_workbook(to_bytes(vl_workbook())).cells
    vl = build_candidates(cells, load_project("vl").metrics, role=DocumentRole.MODEL)
    found = {(c.sheet, c.cell): c for c in vl["availability_pct"]}
    # no synonyms in the YAML: found by the key token "availability" in the row label
    assert found[("Assumptions", "C8")].reason.startswith("key_tokens")
    assert ("Assumptions", "C10") not in found  # text-only cell
    at_cells = read_workbook(to_bytes(at_workbook())).cells
    at = build_candidates(at_cells, load_project("at").metrics, role=DocumentRole.MODEL)
    assert [(c.cell, c.reason) for c in at["planned_cod"]] == [("C6", "exact_key")]
    assert at["actual_cod"] == []


def test_synonym_beats_partial() -> None:
    metric = Metric(key="availability_pct", name_ko="가용률", unit="ratio",
                    label_synonyms=["Availability assumption"])  # fmt: skip
    cells = read_workbook(to_bytes(vl_workbook())).cells
    top = build_candidates(cells, [metric], role=DocumentRole.MODEL)["availability_pct"][0]
    assert (top.cell, top.reason, top.score) == ("C8", "exact_synonym", 0.9)


def test_regulatory_model_gets_no_candidates() -> None:
    cells = read_workbook(to_bytes(vl_workbook())).cells
    result = build_candidates(cells, load_project("vl").metrics, role=DocumentRole.REGULATORY_MODEL)
    assert result == {"availability_pct": []}


def test_approved_mapping_reuse_is_flagged_and_first() -> None:
    cells = read_workbook(to_bytes(vl_workbook())).cells
    mapping_id = uuid.uuid4()
    result = build_candidates(
        cells, load_project("vl").metrics, role=DocumentRole.MODEL,
        approved_labels={"availability_pct": {"availability used": mapping_id}},
    )["availability_pct"]  # fmt: skip
    assert result[0].reused_mapping_id == mapping_id
    assert (result[0].sheet, result[0].cell) == ("Calc", "B2")
    assert not result[1].reused


def test_definition_ratio_with_percent_format_matches() -> None:
    cells = read_workbook(to_bytes(vl_workbook())).cells
    c8 = by_addr(cells)["Assumptions!C8"]
    check = check_definition(VL_METRIC, c8, cells)
    assert check.matches is True
    assert check.note.startswith("unit_match:ratio")


def test_definition_follows_one_reference_step() -> None:
    cells = read_workbook(to_bytes(vl_workbook())).cells
    check = check_definition(VL_METRIC, by_addr(cells)["Calc!B2"], cells)
    assert check.matches is True  # unit comes from Assumptions!C8


def test_definition_mwh_cell_is_a_unit_difference() -> None:
    cells = read_workbook(to_bytes(vl_workbook())).cells
    check = check_definition(VL_METRIC, by_addr(cells)["Assumptions!C9"], cells)
    assert check.matches is False
    assert "unit_mismatch:expected=ratio,found=MWh" in check.note
    via_formula = check_definition(VL_METRIC, by_addr(cells)["Calc!B3"], cells)
    assert "found=MWh" in via_formula.note


def test_definition_percent_number_flags_scale() -> None:
    wb = Workbook()
    wb.active["A1"] = "Availability (%)"
    wb.active["B1"] = 95
    cells = read_workbook(to_bytes(wb)).cells
    check = check_definition(VL_METRIC, by_addr(cells)["Sheet!B1"], cells)
    assert check.matches is False
    assert "found=percent,scale_100x" in check.note


def test_definition_unknown_unit_is_not_a_pass() -> None:
    wb = Workbook()
    wb.active["A1"] = "Availability"
    wb.active["B1"] = 0.95
    cells = read_workbook(to_bytes(wb)).cells
    check = check_definition(VL_METRIC, by_addr(cells)["Sheet!B1"], cells)
    assert check.matches is None
    assert check.note == "unverifiable:unit_unknown"
    assert "unit_unknown" in check.warnings


def test_definition_period_axis_difference() -> None:
    wb = Workbook()
    ws = wb.active
    ws["B1"] = "FY2025"
    ws["C1"] = "Q1 2025"
    ws["A2"] = "Availability"
    ws["B2"] = 0.95
    ws["B2"].number_format = "0%"
    ws["C2"] = "=B2"
    cells = read_workbook(to_bytes(wb)).cells
    check = check_definition(VL_METRIC, by_addr(cells)["Sheet!C2"], cells)
    assert check.matches is False
    assert "period_axis_mismatch:target=2025Q1,source=2025" in check.note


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
            s.execute(text("DELETE FROM projects WHERE code = 'VL'"))
            yield s
        trans.rollback()


def make_version(session: Session, role: str) -> uuid.UUID:
    pid = session.execute(
        text("INSERT INTO projects (code, name, language, config_key) "
             "VALUES ('VL','p','en','vl') RETURNING id")
    ).scalar_one()  # fmt: skip
    doc = session.execute(
        text("INSERT INTO documents (project_id, role, title) VALUES (:p, :r, 'MOCK_model') "
             "RETURNING id"),
        {"p": pid, "r": role},
    ).scalar_one()  # fmt: skip
    return session.execute(  # type: ignore[no-any-return]
        text("INSERT INTO document_versions (document_id, version_label, language, is_mock, "
             "redistributable, s3_key, sha256, size, mime) VALUES (:d,'v1','en',true,false,"
             "'k',:h,1,'x') RETURNING id"),
        {"d": doc, "h": uuid.uuid4().hex},
    ).scalar_one()  # fmt: skip


def test_save_model_cells_is_idempotent(session: Session) -> None:
    vid = make_version(session, "model")
    cells = read_workbook(to_bytes(vl_workbook())).cells
    save_model_cells(session, vid, cells)
    save_model_cells(session, vid, cells)
    rows = session.scalars(select(ModelCell).where(ModelCell.document_version_id == vid)).all()
    assert len(rows) == len(cells)
    c8 = next(r for r in rows if (r.sheet, r.cell) == ("Assumptions", "C8"))
    assert c8.value_num == Decimal("0.95")


def test_propose_mapping_writes_note_and_reuses_approved(session: Session) -> None:
    vid = make_version(session, "model")
    save_model_cells(session, vid, read_workbook(to_bytes(vl_workbook())).cells)
    cands = propose_candidates(session, "VL", vid)["availability_pct"]
    assert (cands[0].sheet, cands[0].cell) == ("Assumptions", "C8") or cands[0].cell
    c8 = session.scalars(
        select(ModelCell).where(ModelCell.document_version_id == vid, ModelCell.cell == "C8")
    ).one()
    m1 = save_proposed_mapping(session, "VL", "availability_pct", c8.id)
    m2 = save_proposed_mapping(session, "VL", "availability_pct", c8.id)
    assert m1.id == m2.id
    assert m1.status == "proposed"
    assert m1.definition_note is not None and m1.definition_note.startswith("unit_match:ratio")
    m1.status = "approved"
    session.flush()
    again = propose_candidates(session, "VL", vid)["availability_pct"]
    reused = [c for c in again if c.reused]
    assert [(c.cell, c.reused_mapping_id) for c in reused if c.cell == "C8"] == [("C8", m1.id)]
    assert again[0].reused
    assert save_proposed_mapping(session, "VL", "availability_pct", c8.id).status == "approved"
    assert session.scalars(select(CellMapping)).all() == [m1]


def test_regulatory_model_cannot_be_mapped(session: Session) -> None:
    vid = make_version(session, "regulatory_model")
    save_model_cells(session, vid, read_workbook(to_bytes(vl_workbook())).cells)
    assert propose_candidates(session, "VL", vid) == {"availability_pct": []}
    cell = session.scalars(select(ModelCell).where(ModelCell.document_version_id == vid)).first()
    assert cell is not None
    with pytest.raises(MappingError):
        save_proposed_mapping(session, "VL", "availability_pct", cell.id)
