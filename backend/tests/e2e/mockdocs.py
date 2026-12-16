"""Small invented documents for the end-to-end tests (no source material is used).

Every file and every sentence is marked MOCK. Numbers come from the CASE JSON in
`tests/fixtures/cases` so the expected values stay in one place.
"""

import datetime as dt
import io
import json
from pathlib import Path
from typing import Any

import pymupdf
from openpyxl import Workbook

FIXTURES = Path(__file__).parents[1] / "fixtures"
PDF = "application/pdf"
CSV = "text/csv"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
JSON = "application/json"


def load_case(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / "cases" / name).read_text(encoding="utf-8"))
    return data


def pdf_bytes(lines: list[str]) -> bytes:
    """Each `HEADING MOCK body` line becomes a bold heading with an indented body line, the
    shape the clause splitter needs."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    y = 100
    for line in lines:
        heading, _, body = line.partition(" MOCK ")
        page.insert_text((60, y), heading, fontsize=13, fontname="hebo")
        page.insert_text((90, y + 16), "MOCK " + body, fontsize=10, fontname="helv")
        y += 50
    data: bytes = doc.tobytes()
    doc.close()
    return data


def xlsx_bytes(rows: list[tuple[str, object, str | None]], *, first_row: int = 1) -> bytes:
    """Sheet `Assumptions`: label in A, value in C, unit in D."""
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Assumptions"
    for i, (label, value, unit) in enumerate(rows, start=first_row):
        ws.cell(i, 1, label)
        if value is not None:
            ws.cell(i, 3, value)
        if unit:
            ws.cell(i, 4, unit)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def outage_csv(case: dict[str, Any], *, only: list[str] | None = None) -> bytes:
    """The outage log of a CASE-2 style JSON, in the column shape `read_outage_csv` takes."""
    lines = ["outage_id,start,end,energy_mwh"]
    for o in case["outages"]:
        if only is not None and o["outage_id"] not in only:
            continue
        lines.append(f"{o['outage_id']},{o['start_utc']},{o['end_utc']},{o['outage_mwh']}")
    return ("\n".join(lines) + "\n").encode()


# --- Viking Link (CASE-1, CASE-2) ----------------------------------------------------------

# SC4 is identical in both issues of the special conditions (CASE-1 expected.note_on_versions).
VL_SC4 = "MOCK Minimum Availability Target is 0.80 of the Maximum Possible Availability."
VL_SC5 = "MOCK Availability Target is 11462422 MWh in each relevant year."
VL_QUOTE_MIN = "Minimum Availability Target is 0.80"
VL_QUOTE_TARGET = "Availability Target is 11462422 MWh"


def vl_conditions(*, extra: str | None = None) -> bytes:
    """Special conditions. `extra` is a clause the other issue does not have, so the two
    issues differ in text while SC4 and SC5 stay the same."""
    lines = [f"SC4 {VL_SC4}", f"SC5 {VL_SC5}"]
    if extra:
        lines.append(f"SC6 MOCK {extra}")
    return pdf_bytes(lines)


def vl_model(value: float) -> bytes:
    """Seller model with the availability assumption on `Assumptions!C8` (CASE-2 inputs)."""
    filler = [(f"MOCK filler {n}", None, None) for n in range(1, 8)]
    return xlsx_bytes([*filler, ("가용률", value, None)])


def approval_pdf(outage_id: str) -> bytes:
    return pdf_bytes([f"{outage_id} MOCK Allowed outage specification for {outage_id}."])


def notice_pdf(outage_id: str) -> bytes:
    return pdf_bytes([f"{outage_id} MOCK Operator notice for {outage_id}."])


# --- AT Solar (CASE-3) ----------------------------------------------------------------------

AT_QUOTES = {
    "contract_cod": "no sea posterior al 2019-06-30",
    "termination": "transcurridos 12 meses desde la fecha COD",
    "change_limit": "no superior a 3 años",
}


def at_contract() -> bytes:
    """Clauses of the model contract. 7.1(d) cites 10.1(k) while the penalty text is in
    10.1(l), as in CASE-3 expected.cross_reference_finding."""
    return pdf_bytes(
        [
            f"7.1(a) MOCK La fecha COD {AT_QUOTES['contract_cod']}.",
            "7.1(d) MOCK La penalidad por retraso se aplica según la cláusula 10.1(k).",
            f"7.1(e) MOCK El comprador puede pedir la terminación {AT_QUOTES['termination']}.",
            "7.1(f) MOCK La fecha COD solo cambia por la cláusula 18, "
            f"{AT_QUOTES['change_limit']}.",
            "10.1(k) MOCK La falta de entrega de la garantía constituye incumplimiento.",
            "10.1(l) MOCK La penalidad por retraso se calcula por cada día de retraso.",
        ]
    )


def at_signed_terms(contract_cod: str) -> bytes:
    return json.dumps({"note": "MOCK signed terms", "contract_cod": contract_cod}).encode()


def at_milestones() -> bytes:
    return b"ts,capacity_online_mw\n2019-11-29T00:00Z,180\n"


def at_model(planned_cod: dt.date) -> bytes:
    return xlsx_bytes([("모델 예정 COD", planned_cod, None)], first_row=6)
