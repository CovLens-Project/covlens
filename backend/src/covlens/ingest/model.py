"""Financial model reader (03 §4.3, B-06).

Reads an Excel workbook twice with openpyxl, once for formulas (`data_only=False`) and once for
the last cached values (`data_only=True`). Nothing is recalculated here (rule 1): a formula whose
cached value is missing is reported as a warning, never evaluated.
"""

import datetime as dt
import io
import re
from collections.abc import Iterable
from decimal import Decimal
from pathlib import Path
from typing import Any

from openpyxl import load_workbook  # type: ignore[import-untyped]
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from covlens.db.models.documents import CellMapping, ModelCell

UNIT_DATE = "date"
UNIT_RATIO = "ratio"  # value stored as a fraction (0.95), usually shown with a % number format
UNIT_PERCENT = "percent"  # value stored as a percentage number (95)
UNIT_MWH = "MWh"

# Short unit cells next to a value ("%", "MWh"), compared case-insensitively.
_ADJACENT_UNITS = {"%": UNIT_PERCENT, "mwh": UNIT_MWH}


class ModelWarning(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: str
    sheet: str
    cell: str


class CellRecord(BaseModel):
    """One non-empty workbook cell. Dates are kept as ISO text with unit `date`."""

    model_config = ConfigDict(frozen=True)

    sheet: str
    cell: str
    row_label: str | None = None
    value_num: Decimal | None = None
    value_text: str | None = None
    formula: str | None = None
    unit: str | None = None


class ModelRead(BaseModel):
    model_config = ConfigDict(frozen=True)

    cells: list[CellRecord]
    warnings: list[ModelWarning]


def _open(source: bytes | Path, *, data_only: bool) -> Any:
    stream = io.BytesIO(source) if isinstance(source, bytes) else source
    # keep_vba=False drops any VBA project when loading .xlsm. openpyxl has no macro engine, so
    # nothing in the workbook can run: we only parse XML parts (03 §4.3 "매크로는 실행하지 않는다").
    return load_workbook(stream, data_only=data_only, keep_vba=False, keep_links=False)


def _formula_text(raw: Any) -> str | None:
    if isinstance(raw, str):
        return raw if raw.startswith("=") else None
    # Array and data-table formulas are objects; `.text` holds the formula for arrays.
    text = getattr(raw, "text", None)
    return text if isinstance(text, str) else None


def _is_formula(cell: Any) -> bool:
    return bool(cell.data_type == "f")


def _to_number(value: Any) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
        return None
    return Decimal(str(value))


def row_label_for(cells_in_row: Iterable[tuple[int, str | None]], column: int) -> str | None:
    """Leftmost text cell to the left of `column`, as the row label.

    `cells_in_row` is (column index, plain text or None for non-text cells).
    """
    for col, text in sorted(cells_in_row, key=lambda item: item[0]):
        if col >= column:
            return None
        if text is not None and text.strip():
            return text.strip()
    return None


def infer_unit(
    *, is_date: bool, number_format: str, row_label: str | None, right_text: str | None
) -> str | None:
    """Unit as far as the workbook says it. None when unknown (never guessed)."""
    if is_date:
        return UNIT_DATE
    if "%" in number_format:
        return UNIT_RATIO
    fmt = number_format.lower()
    label = (row_label or "").lower()
    if "mwh" in fmt or "mwh" in label:
        return UNIT_MWH
    if "%" in label or "percent" in label:
        return UNIT_PERCENT
    if right_text is not None:
        return _ADJACENT_UNITS.get(right_text.strip().lower())
    return None


def read_workbook(source: bytes | Path) -> ModelRead:
    wb_formulas = _open(source, data_only=False)
    wb_values = _open(source, data_only=True)
    cells: list[CellRecord] = []
    warnings: list[ModelWarning] = []
    try:
        for ws in wb_formulas.worksheets:
            ws_values = wb_values[ws.title]
            plain_text: dict[int, dict[int, str | None]] = {}
            for row in ws.iter_rows():
                for c in row:
                    if _is_formula(c):
                        continue
                    plain_text.setdefault(c.row, {})[c.column] = (
                        c.value if isinstance(c.value, str) else None
                    )
            for row in ws.iter_rows():
                for c in row:
                    formula = _formula_text(c.value) if _is_formula(c) else None
                    cached = ws_values[c.coordinate].value
                    if formula is None and c.value is None:
                        continue
                    if formula is not None and cached is None:
                        warnings.append(
                            ModelWarning(
                                code="formula_without_cached_value",
                                sheet=ws.title,
                                cell=c.coordinate,
                            )
                        )
                    row_texts = plain_text.get(c.row, {})
                    label = row_label_for(row_texts.items(), c.column)
                    is_date = isinstance(cached, dt.date)
                    right = row_texts.get(c.column + 1)
                    unit = infer_unit(
                        is_date=is_date,
                        number_format=c.number_format or "",
                        row_label=label,
                        right_text=right,
                    )
                    value_num = _to_number(cached)
                    value_text: str | None = None
                    if isinstance(cached, dt.datetime):
                        if cached.time() != dt.time(0):
                            warnings.append(
                                ModelWarning(
                                    code="datetime_truncated_to_date",
                                    sheet=ws.title,
                                    cell=c.coordinate,
                                )
                            )
                        value_text = cached.date().isoformat()
                    elif isinstance(cached, dt.date):
                        value_text = cached.isoformat()
                    elif isinstance(cached, bool):
                        value_text = "TRUE" if cached else "FALSE"
                    elif isinstance(cached, str):
                        value_text = cached
                    cells.append(
                        CellRecord(
                            sheet=ws.title,
                            cell=c.coordinate,
                            row_label=label,
                            value_num=value_num,
                            value_text=value_text,
                            formula=formula,
                            unit=unit,
                        )
                    )
    finally:
        wb_formulas.close()
        wb_values.close()
    return ModelRead(cells=cells, warnings=warnings)


def save_model_cells(session: Session, document_version_id: Any, cells: list[CellRecord]) -> int:
    """Store cells for one document version. Re-saving the same version is idempotent.

    Rows are matched by (sheet, cell) and updated in place so `cell_mappings` that point at them
    stay valid. Stale rows are removed only when no mapping references them.
    """
    existing = {
        (row.sheet, row.cell): row
        for row in session.scalars(
            select(ModelCell).where(ModelCell.document_version_id == document_version_id)
        )
    }
    seen: set[tuple[str, str]] = set()
    for rec in cells:
        key = (rec.sheet, rec.cell)
        seen.add(key)
        row = existing.get(key)
        if row is None:
            row = ModelCell(document_version_id=document_version_id, sheet=rec.sheet,
                            cell=rec.cell)  # fmt: skip
            session.add(row)
        row.row_label = rec.row_label
        row.value_num = rec.value_num
        row.value_text = rec.value_text
        row.formula = rec.formula
        row.unit = rec.unit
    referenced = set(
        session.scalars(
            select(CellMapping.model_cell_id).where(
                CellMapping.model_cell_id.in_([r.id for r in existing.values()])
            )
        )
    )
    for key, row in existing.items():
        if key not in seen and row.id not in referenced:
            session.delete(row)
    session.flush()
    return len(cells)


_REF = re.compile(
    r"(?<![A-Za-z0-9_.])(?:(?:'(?P<q>[^']+)'|(?P<s>[A-Za-z0-9_.]+))!)?"
    r"\$?(?P<c>[A-Z]{1,3})\$?(?P<r>[0-9]+)(?P<range>:\$?[A-Z]{1,3}\$?[0-9]+)?(?![A-Za-z0-9_(])"
)
_STRING = re.compile(r'"[^"]*"')


def formula_references(formula: str, default_sheet: str) -> list[tuple[str, str]]:
    """Single-cell references (sheet, address) in a formula. Ranges are not followed."""
    refs: list[tuple[str, str]] = []
    for m in _REF.finditer(_STRING.sub('""', formula)):
        if m["range"]:
            continue
        refs.append((m["q"] or m["s"] or default_sheet, f"{m['c']}{m['r']}"))
    return refs
