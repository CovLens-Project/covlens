"""B-02 second fix (D-30): contents pages, roman numerals, formula noise, definitions, mock `N.`.

Every document here is a made-up copy of a layout seen in the real contract, licence and mock
files (positions, fonts, line shapes); the sentences are invented and the files are `MOCK_`.
"""

import io

import docx
import pymupdf
import pytest

from covlens.domain.config import ascii_digits, load_project
from covlens.ingest.clauses import ClauseDraft, split_clauses
from covlens.ingest.refs import link_references
from covlens.ingest.text import (
    DOCX_MIME,
    PDF_MIME,
    PageText,
    TextBlock,
    TextExtraction,
    TextLine,
    extract_text,
)

VL = load_project("vl")
AT = load_project("at")

Item = tuple[float, float, str, str, float]  # x, y, text, font (tiro/tibo), size


def _pdf(pages: list[list[Item]], width: float, height: float) -> bytes:
    doc = pymupdf.open()
    for items in pages:
        page = doc.new_page(width=width, height=height)
        # embedded copies of Times: the built-in simple fonts turn curly quotes into dots
        for name in ("tiro", "tibo"):
            page.insert_font(fontname=f"E{name}", fontbuffer=pymupdf.Font(name).buffer)
        for x, y, text, font, size in items:
            # shifted below the page's top margin band, where a lone integer is furniture
            page.insert_text(
                (x, y + 40 if y < 700 else y), text, fontsize=size, fontname=f"E{font}"
            )
    data: bytes = doc.tobytes()
    doc.close()
    return data


def _split_at(pdf: bytes) -> list[ClauseDraft]:
    return split_clauses(
        extract_text(pdf, PDF_MIME), AT.clause_patterns, "es", AT.definition_patterns
    )


def _split_vl(pdf: bytes) -> list[ClauseDraft]:
    return split_clauses(
        extract_text(pdf, PDF_MIME), VL.clause_patterns, "en", VL.definition_patterns
    )


def _keys(drafts: list[ClauseDraft]) -> list[str]:
    return [d.clause_no for d in drafts]


def _by_no(drafts: list[ClauseDraft]) -> dict[str, ClauseDraft]:
    return {d.clause_no: d for d in drafts}


def _docx(paragraphs: list[str]) -> bytes:
    document = docx.Document()
    for text in paragraphs:
        document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


# --- 1. contents pages whose page numbers stand alone at the right edge -----------------------
def _contents_page(entries: list[tuple[str, str, int]], header: bool) -> list[Item]:
    items: list[Item] = []
    if header:
        items.append((53, 60, "CLÁUSULAS", "tibo", 12))
    y = 90.0
    for number, title, page in entries:
        dotted = "." in number
        bold = "tibo" if not dotted else "tiro"
        size = 12 if not dotted else 11
        items += [
            (53, y, number, bold, size),
            (103 if dotted else 89, y, title, bold, size),
            (535, y, str(page), bold, size),
        ]
        y += 16
    return items


def _contents_and_body_pdf() -> bytes:
    first = _contents_page(
        [
            ("16.3", "Aumento mock", 54),
            ("17", "CAMBIO MOCK", 55),
            ("18", "EVENTOS MOCK", 56),
            ("18.1", "Eventos mock", 56),
            ("19", "INCUMPLIMIENTOS MOCK", 62),
        ],
        header=True,
    )
    # the second contents page has no header line (it continues the first)
    second = _contents_page(
        [
            ("19.1", "Mock uno", 62),
            ("19.2", "Mock dos", 63),
            ("20", "OTROS MOCK", 64),
            ("20.1", "Mock tres", 64),
            ("21", "FINAL MOCK", 65),
        ],
        header=False,
    )
    body: list[Item] = [
        (53, 90, "18", "tibo", 14),
        (89, 90, "EVENTOS EXTRAORDINARIOS MOCK", "tibo", 14),
        (53, 130, "Texto mock de la cláusula dieciocho.", "tiro", 12),
        (53, 200, "Anexo III", "tibo", 12),
        (53, 230, "Texto mock del anexo.", "tiro", 12),
    ]
    return _pdf([first, second, body], 612, 792)


def test_contents_pages_with_standalone_page_numbers_are_skipped(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level("INFO", logger="covlens.ingest.clauses"):
        drafts = _split_at(_contents_and_body_pdf())
    by_no = _by_no(drafts)
    assert _keys(drafts) == ["18", "Anexo III"]
    assert by_no["18"].page_from == 3 and by_no["Anexo III"].page_from == 3
    assert "skipped page 2 as contents page (page-number column)" in caplog.text


def test_table_with_two_integer_columns_is_not_a_contents_page() -> None:
    table: list[Item] = [
        (53, 90, "7", "tibo", 14),
        (89, 90, "TABLA MOCK", "tibo", 14),
    ]
    for row in range(8):
        table += [(53, 130 + row * 14, str(10 + row), "tiro", 11)]
        table += [(535, 130 + row * 14, str(100 + row), "tiro", 11)]
    drafts = _split_at(_pdf([table], 612, 792))
    assert _keys(drafts) == ["7"]
    assert "107" in drafts[0].text


# --- 2. roman numerals --------------------------------------------------------------------
def _roman_pdf(item_x: float, roman_x: float) -> bytes:
    page: list[Item] = [
        (53, 60, "6", "tibo", 14),
        (89, 60, "PAGOS MOCK", "tibo", 14),
        (53, 90, "6.1", "tibo", 12),
        (89, 90, "Pagos mock", "tibo", 12),
        (item_x, 120, "(a)", "tibo", 12),
        (item_x, 134, "el primer pago mock:", "tiro", 12),
    ]
    y = 150.0
    for token in ["(i)", "(ii)", "(iii)", "(iv)", "(v)"]:
        page += [(roman_x, y, token, "tibo", 12), (roman_x, y + 14, "caso mock;", "tiro", 12)]
        y += 30
    page += [(item_x, y, "(b)", "tibo", 12), (item_x, y + 14, "el segundo pago mock", "tiro", 12)]
    y += 40
    for letter in "cdefgh":
        page += [(item_x, y, f"({letter})", "tibo", 12), (item_x, y + 14, "pago mock", "tiro", 12)]
        y += 30
    # "(i)" right after "(h)" is a letter; the "(i)" list that follows is roman
    page += [(item_x, y, "(i)", "tibo", 12), (item_x, y + 14, "pago mock i", "tiro", 12)]
    y += 30
    for token in ["(i)", "(ii)", "(iii)"]:
        page += [(roman_x, y, token, "tibo", 12), (roman_x, y + 14, "caso mock;", "tiro", 12)]
        y += 30
    page += [(53, y, "6.2", "tibo", 12), (89, y, "Otro mock", "tibo", 12)]
    return _pdf([page], 612, 792)


EXPECTED_ROMAN = [
    "6",
    "6.1",
    "6.1(a)",
    "6.1(b)",
    "6.1(c)",
    "6.1(d)",
    "6.1(e)",
    "6.1(f)",
    "6.1(g)",
    "6.1(h)",
    "6.1(i)",
    "6.2",
]


@pytest.mark.parametrize("roman_x", [82.0, 54.0])  # indented as in the PDF, and not indented
def test_roman_items_stay_in_the_text_of_the_letter_above(roman_x: float) -> None:
    drafts = _split_at(_roman_pdf(54.0, roman_x))
    assert _keys(drafts) == EXPECTED_ROMAN
    by_no = _by_no(drafts)
    assert "(v)" in by_no["6.1(a)"].text and "(iv)" in by_no["6.1(a)"].text
    assert by_no["6.1(i)"].text.count("(i)") == 2  # its own letter and its roman list
    assert "(iii)" in by_no["6.1(i)"].text


def test_roman_items_of_docx_follow_the_letter_sequence() -> None:
    paragraphs = ["3.2 Pagos mock", "(a) uno", "(i) romano uno", "(ii) romano dos"]
    paragraphs += ["(iii) romano tres", "(iv) romano cuatro", "(v) romano cinco", "(b) dos"]
    paragraphs += ["(c) tres", "(i) otro romano", "(v) otro cinco", "(A) mayúscula", "(d) cuatro"]
    drafts = split_clauses(
        extract_text(_docx(paragraphs), DOCX_MIME),
        AT.clause_patterns,
        "es",
        AT.definition_patterns,
    )
    assert _keys(drafts) == ["3.2", "3.2(a)", "3.2(b)", "3.2(c)", "3.2(d)"]
    assert "(v) romano cinco" in drafts[1].text
    assert "(i) otro romano" in drafts[3].text


# --- 3. formula noise ---------------------------------------------------------------------
def _extraction(lines: list[tuple[str, float, float, float, bool]]) -> TextExtraction:
    """One page of (text, x, y, font size, bold) lines, one block per line."""
    blocks = []
    for text, x, y, size, bold in lines:
        box = (x, y, x + 8 * len(text), y + size)
        line = TextLine(text=text, bbox=box, font_size=size, bold=bold)
        blocks.append(TextBlock(text=text, bbox=box, font_size=size, bold=bold, lines=[line]))
    page = PageText(number=1, text_extractable=True, width=612, height=792, blocks=blocks)
    return TextExtraction(sha256="0" * 64, mime=PDF_MIME, paginated=True, pages=[page])


def test_garbled_formula_digits_never_start_a_clause() -> None:
    extraction = _extraction(
        [
            ("7", 53, 90, 14, True),
            ("7.1", 53, 120, 12, True),
            ("Fórmula mock", 89, 120, 12, True),
            ("۴۷", 113, 150, 13.5, False),
            ("۴ۯۻܕ=", 84, 180, 13.5, False),
            ("۷ۼ۾۾ = ۴܂۱ܕ=", 248, 210, 13.5, False),
            ("۳.۲ texto", 53, 240, 13.5, True),
            ("Fin mock", 53, 270, 12, False),
        ]
    )
    drafts = split_clauses(extraction, AT.clause_patterns, "es")
    assert _keys(drafts) == ["7", "7.1"]
    assert "۴۷" in drafts[1].text and "Fin mock" in drafts[1].text


@pytest.mark.parametrize(
    ("regex", "expected"),
    [
        (r"\d{1,3}", "[0-9]{1,3}"),
        (r"[^\W\d_]+", "[^\\W0-9_]+"),
        (r"\\d", r"\\d"),  # an escaped backslash followed by "d"
        (r"\w+\.\s", r"\w+\.\s"),
    ],
)
def test_ascii_digits_rewrite(regex: str, expected: str) -> None:
    assert ascii_digits(regex) == expected


def test_clause_patterns_do_not_accept_non_ascii_digits() -> None:
    for pattern in AT.clause_patterns + VL.clause_patterns:
        assert pattern.compiled.match("٣") is None
        assert pattern.compiled.match("٣.٢") is None


# --- 4. definitions -----------------------------------------------------------------------
def _term_and_rest(x: float, y: float, term: str, rest: str) -> list[Item]:
    width = pymupdf.Font("tibo").text_length(term + " ", fontsize=12)
    return [(x, y, term, "tibo", 12), (x + width, y, rest, "tiro", 12)]


def _definitions_at_page() -> list[Item]:
    items: list[Item] = [
        (53, 60, "1", "tibo", 14),
        (89, 60, "DEFINICIONES MOCK", "tibo", 14),
        (53, 90, "1.1", "tibo", 12),
        (89, 90, "Definiciones mock", "tibo", 12),
        (53, 110, "En este contrato mock los términos siguientes significan:", "tiro", 12),
    ]
    items += _term_and_rest(
        68,
        140,
        "“Acreedores”",
        "significa los acreedores mock.",
    )
    items += _term_and_rest(68, 170, "“Ajuste Estimado”", "tiene el sentido de la cláusula 7.1.")
    items += _term_and_rest(68, 200, "“Base” o “Bases”", "significa la base mock,")
    items += [(68, 214, "según la cláusula 7.1(d) mock.", "tiro", 12)]
    items += _term_and_rest(68, 244, "“Cambio de Control”", "significa cualquiera de:")
    items += [
        (75, 258, "(a)", "tiro", 12),
        (75, 272, "una venta mock; o", "tiro", 12),
        (75, 296, "(b)", "tiro", 12),
        (75, 310, "una fusión mock.", "tiro", 12),
    ]
    items += [
        (53, 350, "1.2", "tibo", 12),
        (89, 350, "Interpretación mock", "tibo", 12),
        (53, 370, "Véase la cláusula 1.1 mock.", "tiro", 12),
    ]
    return items


def test_definitions_clause_is_split_per_term() -> None:
    drafts = _split_at(_pdf([_definitions_at_page()], 612, 792))
    assert _keys(drafts) == [
        "1",
        "1.1",
        "1.1:Acreedores",
        "1.1:Ajuste Estimado",
        "1.1:Base",
        "1.1:Cambio de Control",
        "1.2",
    ]
    by_no = _by_no(drafts)
    assert "Acreedores" not in by_no["1.1"].text
    assert "En este contrato mock" in by_no["1.1"].text
    assert "según la cláusula 7.1(d)" in by_no["1.1:Base"].text  # a wrapped line stays
    control = by_no["1.1:Cambio de Control"].text
    assert "(a)" in control and "una fusión mock" in control  # items stay in the definition
    assert "1.1(a)" not in by_no and "1.1:Cambio de Control(a)" not in by_no
    assert by_no["1.1:Base"].page_from == 1


def test_definition_keys_survive_reference_linking() -> None:
    drafts = _split_at(_pdf([_definitions_at_page()], 612, 792))
    refs = link_references(drafts)
    resolved = {(r.from_clause_no, r.to_clause_no): r for r in refs}
    assert resolved[("1.2", "1.1")].resolved_no == "1.1"
    assert ("1.1:Ajuste Estimado", "7.1") in resolved  # a citation inside a definition


def test_definitions_in_docx_paragraphs() -> None:
    paragraphs = ["1.1 Definiciones mock", "En este contrato mock:"]
    paragraphs += ["“Acreedores” significa los acreedores mock.", "“Base” o “Bases” significa x."]
    paragraphs += ["“Cambio” tiene el sentido mock.", "(a) algo mock", "1.2 Otro mock"]
    drafts = split_clauses(
        extract_text(_docx(paragraphs), DOCX_MIME),
        AT.clause_patterns,
        "es",
        AT.definition_patterns,
    )
    assert _keys(drafts) == [
        "1.1",
        "1.1:Acreedores",
        "1.1:Base",
        "1.1:Cambio",
        "1.2",
    ]
    assert "(a) algo mock" in drafts[3].text


def _definitions_vl_pages() -> list[list[Item]]:
    first: list[Item] = [
        (75, 60, "Special Condition 1: Mock Definitions", "tibo", 12),
        (75, 90, "5.", "tibo", 12),
        (75, 110, "In this mock condition the following terms apply:", "tiro", 12),
        (75, 140, "“Cap Level”(CLt)", "tiro", 12),
        (209, 140, "means the mock cap,", "tiro", 12),
        (209, 154, "as set out in paragraph 3.", "tiro", 12),
        (75, 190, "“Availability Incentive", "tiro", 12),
        (75, 204, "Period”", "tiro", 12),
        (209, 190, "means the mock period.", "tiro", 12),
        (75, 250, "“Allowed Outage”", "tiro", 12),
        (209, 250, "means an outage:", "tiro", 12),
        (209, 264, "(a)", "tiro", 12),
        (209, 278, "made up one;", "tiro", 12),
        (209, 302, "(b)", "tiro", 12),
        (209, 316, "made up two.", "tiro", 12),
    ]
    second: list[Item] = [
        (209, 60, "and the mock tail of the outage.", "tiro", 12),
        (75, 100, "“Floor Level” (FLt)", "tiro", 12),
        (209, 100, "means the mock floor.", "tiro", 12),
        (75, 150, "6.", "tibo", 12),
        (75, 170, "Mock next paragraph.", "tiro", 12),
    ]
    return [first, second]


def test_two_column_definitions_are_paired_by_height() -> None:
    drafts = _split_vl(_pdf(_definitions_vl_pages(), 595, 842))
    assert _keys(drafts) == [
        "SC1",
        "SC1.5",
        "SC1.5:Cap Level",
        "SC1.5:Availability Incentive Period",
        "SC1.5:Allowed Outage",
        "SC1.5:Floor Level",
        "SC1.6",
    ]
    by_no = _by_no(drafts)
    assert "following terms apply" in by_no["SC1.5"].text
    assert "Cap Level" not in by_no["SC1.5"].text
    cap = by_no["SC1.5:Cap Level"].text
    assert cap.startswith("“Cap Level”(CLt)") and "means the mock cap" in cap
    assert "paragraph 3" in cap and "Allowed" not in cap
    assert "means the mock period" in by_no["SC1.5:Availability Incentive Period"].text
    outage = by_no["SC1.5:Allowed Outage"]
    assert "(b)" in outage.text and "mock tail" in outage.text  # item and next page's tail
    assert outage.page_from == 1 and outage.page_to == 2
    assert "means the mock floor" in by_no["SC1.5:Floor Level"].text
    assert not any("(a)" in k or "(b)" in k for k in by_no)


# --- 5. "(m) text" on one line ---------------------------------------------------------------
def _joined_item_page(citation: bool) -> bytes:
    page: list[Item] = [
        (53, 60, "10", "tibo", 14),
        (89, 60, "GARANTÍAS MOCK", "tibo", 14),
        (53, 90, "10.1", "tibo", 12),
        (89, 90, "Garantía mock", "tibo", 12),
        (53, 120, "(k)", "tiro", 12),
        (53, 134, "la garantía mock se renueva;", "tiro", 12),
        (53, 170, "(l)", "tiro", 12),
        (53, 184, "la penalidad mock se aplica;", "tiro", 12),
    ]
    if citation:
        page += [(82, 214, "(m) citado a mitad de un párrafo mock", "tiro", 12)]
    page += [(53, 240, "(m) la última regla mock en una sola línea", "tiro", 12)]
    return _pdf([page], 612, 792)


def test_item_number_and_text_on_one_line_is_a_heading_after_its_sibling() -> None:
    drafts = _split_at(_joined_item_page(citation=False))
    assert _keys(drafts) == ["10", "10.1", "10.1(k)", "10.1(l)", "10.1(m)"]


def test_citation_not_at_the_item_indent_is_not_a_heading() -> None:
    drafts = _split_at(_joined_item_page(citation=True))
    assert _keys(drafts) == ["10", "10.1", "10.1(k)", "10.1(l)", "10.1(m)"]
    assert "citado a mitad" in _by_no(drafts)["10.1(l)"].text


def test_item_that_does_not_follow_its_sibling_is_not_a_heading() -> None:
    page: list[Item] = [
        (53, 60, "10", "tibo", 14),
        (89, 60, "GARANTÍAS MOCK", "tibo", 14),
        (53, 90, "10.1", "tibo", 12),
        (53, 120, "(a)", "tiro", 12),
        (53, 134, "primera regla mock", "tiro", 12),
        (53, 170, "(m) cita mock en el margen izquierdo", "tiro", 12),
    ]
    assert _keys(_split_at(_pdf([page], 612, 792))) == ["10", "10.1", "10.1(a)"]


# --- 6. one-page MOCK_ documents with "N. Title" ---------------------------------------------
def _mock_document(titles: list[str], signature: str) -> bytes:
    page: list[Item] = [
        (57, 40, "DOCUMENTO MOCK - NO ES UN DOCUMENTO REAL", "tibo", 13),
        (57, 60, "Datos de ejemplo. No usar como fuente.", "tibo", 9.5),
        (57, 72, "MOCK", "tibo", 9.5),
        (57, 84, "Generado para pruebas", "tibo", 9.5),
        (57, 115, "Confirmación mock", "tibo", 14),
        (57, 140, "Ref. cláusula 7.1 del contrato mock", "tiro", 10.5),
    ]
    y = 170.0
    for number, title in enumerate(titles, start=1):
        page += [(57, y, f"{number}. {title}", "tibo", 11)]
        page += [(57, y + 14, f"Texto mock del punto {number}.", "tiro", 10.5)]
        y += 44
    page += [(57, y, signature, "tiro", 10.5), (57, 793, "MOCK pie de página", "tiro", 8.5)]
    return _pdf([page], 595, 842)


def test_mock_document_numbers_split_in_spanish() -> None:
    titles = ["Partes", "Objeto", "Fecha de Operación Comercial"]
    titles += ["Límite de modificación (cláusula 7.1(f))", "Observaciones"]
    drafts = _split_at(_mock_document(titles, "Firmas:"))
    assert _keys(drafts) == ["1", "2", "3", "4", "5"]
    by_no = _by_no(drafts)
    assert by_no["3"].heading == "3. Fecha de Operación Comercial"
    assert "Texto mock del punto 4." in by_no["4"].text
    assert "Firmas:" in by_no["5"].text


def test_mock_document_numbers_split_in_english() -> None:
    titles = ["Purpose", "Interconnector Outage concerned", "Period", "Opinion"]
    titles += ["Licensee opinion on Exceptional Event"]
    drafts = _split_vl(_mock_document(titles, "Signed:"))
    assert _keys(drafts) == ["1", "2", "3", "4", "5"]


def test_plain_numbered_list_in_the_body_is_not_a_clause() -> None:
    page: list[Item] = [
        (53, 60, "7", "tibo", 14),
        (89, 60, "LISTA MOCK", "tibo", 14),
        (53, 90, "7.1", "tibo", 12),
        (53, 120, "1. primer punto mock", "tiro", 12),
        (53, 134, "2. segundo punto mock", "tiro", 12),
    ]
    assert _keys(_split_at(_pdf([page], 612, 792))) == ["7", "7.1"]
