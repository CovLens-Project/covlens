"""B-02 (real structure): clause splitting of PDFs shaped like the licence and model contract.

The originals are not in the repository. The mock PDFs below copy only their layout: where
numbers and headings sit, which fonts carry them, what a contents page and a running header
look like. All sentences are made up.
"""

import pymupdf
import pytest

from covlens.domain.config import load_project
from covlens.ingest.clauses import ClauseDraft, normalize_clause_no, split_clauses
from covlens.ingest.refs import find_references, link_references
from covlens.ingest.text import PDF_MIME, extract_text
from covlens.search.hybrid import extract_clause_numbers

EN = load_project("vl").clause_patterns
ES = load_project("at").clause_patterns

# (x, y, text, font, size). Fonts: tiro = Times, tibo = Times Bold.
Item = tuple[float, float, str, str, float]


def _pdf(pages: list[list[Item]], width: float, height: float) -> bytes:
    doc = pymupdf.open()
    for items in pages:
        page = doc.new_page(width=width, height=height)
        for x, y, text, font, size in items:
            page.insert_text((x, y), text, fontsize=size, fontname=font)
    data: bytes = doc.tobytes()
    doc.close()
    return data


def _split(pdf: bytes, patterns: list, language: str) -> list[ClauseDraft]:  # type: ignore[type-arg]
    return split_clauses(extract_text(pdf, PDF_MIME), patterns, language)


def _by_no(drafts: list[ClauseDraft]) -> dict[str, ClauseDraft]:
    return {d.clause_no: d for d in drafts}


def _number(page: int) -> Item:
    return (500, 815, str(page), "tiro", 9)


def vl_mock_pdf() -> bytes:
    """MOCK_VL_special_conditions.pdf: A4, headings bold at body size, numbers on own lines."""
    cover: list[Item] = [(72, 120, "MOCK Special Conditions of a made-up licence", "tibo", 16)]
    contents: list[Item] = [(72, 80, "Contents", "tiro", 14)]
    for row, (title, page) in enumerate(
        [
            ("Special Condition 1: Mock Definitions", 3),
            ("Special Condition 4: Mock Availability Incentive", 4),
        ]
    ):
        contents.append((72, 110 + row * 22, f"{title} {'.' * 30} {page}", "tiro", 14))
    contents.append(_number(2))

    sc1: list[Item] = [
        (72, 80, "Special Condition 1: Mock Definitions", "tibo", 12),
        (72, 120, "1.", "tiro", 12),
        (72, 160, "In this mock condition a made-up term is defined.", "tiro", 12),
        (72, 200, "2.", "tiro", 12),
        (72, 240, "See paragraph 18 of Special Condition 4 for the mock formula, and", "tiro", 12),
        (72, 254, "Special Condition 4 paragraph 21 for the mock limit.", "tiro", 12),
        _number(3),
    ]
    sc4: list[Item] = [
        (72, 80, "Special Condition 4: Mock Availability Incentive", "tibo", 12),
        (72, 110, "Part A: Mock Incentive Payments", "tiro", 12),
        (72, 150, "1.", "tiro", 12),
        (72, 190, "The mock operator is paid a made-up incentive.", "tiro", 12),
        (72, 230, "2.", "tiro", 12),
        (72, 270, "Payments follow the mock schedule.", "tiro", 12),
        (72, 310, "3.", "tiro", 12),
        (72, 350, "Part J of special condition 3 does not apply here.", "tiro", 12),
        (72, 390, "18.", "tiro", 12),
        (72, 430, "Mock availability is the hourly figure, where:", "tiro", 12),
        (100, 470, "(a)", "tiro", 12),
        (100, 500, "the mock capacity is the declared figure;", "tiro", 12),
        (211, 540, "(a)", "tiro", 12),
        (211, 570, "a deeper made-up item that stays in the text.", "tiro", 12),
        (100, 610, "(b)", "tiro", 12),
        (100, 640, "the mock outage is deducted; see paragraph 3 for the mock cap.", "tiro", 12),
        _number(4),
    ]
    return _pdf([cover, contents, sc1, sc4], 595, 842)


def at_mock_pdf() -> bytes:
    """MOCK_AT_contract.pdf: letter size, bold numbers beside titles, contents without leaders."""
    furniture: list[Item] = [
        (53, 30, "Modelo de Contrato Mock de ejemplo", "tibo", 9),
        (53, 42, "Versión del 24 de mayo de 2016", "tiro", 9),
    ]

    def foot(page: int) -> Item:
        return (53, 775, f"Página {page}", "tiro", 9)

    cover: list[Item] = [(53, 200, "MOCK Contrato de ejemplo", "tibo", 20)]
    contents: list[Item] = [*furniture, (53, 80, "CLÁUSULAS 5", "tibo", 12)]
    for row, number in enumerate(["1.1", "1.2", "7", "7.1", "10", "10.1", "18"]):
        contents.append((53, 110 + row * 16, number, "tiro", 11))
    contents.append(foot(2))

    art7: list[Item] = [
        *furniture,
        (53, 90, "7", "tibo", 14),
        (82, 90, "OPERACIÓN COMERCIAL MOCK", "tibo", 14),
        (53, 120, "7.1", "tibo", 12),
        (82, 120, "Pagos mock de ejemplo", "tibo", 12),
        (53, 150, "El contratista mock paga lo siguiente:", "tiro", 12),
    ]
    for row, letter in enumerate("abcd"):
        y = 190 + row * 70
        art7.append((53, y, f"({letter})", "tibo", 12))
        art7.append(
            (53, y + 30, f"el pago mock {letter} se hace en la fecha prevista;", "tiro", 12)
        )
        if letter == "b":
            art7.append(
                (82, y + 48, "(i) un caso mock más profundo que queda en el texto;", "tibo", 12)
            )
    art7.append(foot(3))

    art10: list[Item] = [
        *furniture,
        (53, 90, "10", "tibo", 14),
        (82, 90, "GARANTÍAS DE CUMPLIMIENTO MOCK", "tibo", 14),
        (53, 120, "10.1", "tibo", 12),
        (82, 120, "Garantía de Cumplimiento mock", "tibo", 12),
        (53, 160, "(k)", "tibo", 12),
        (53, 190, "la garantía mock se renueva cada año;", "tiro", 12),
        (53, 230, "(l)", "tibo", 12),
        (53, 260, "la penalidad mock se aplica según la cláusula 7.1(d);", "tiro", 12),
        (53, 300, "(m) la última regla mock en una sola línea", "tibo", 12),
        foot(4),
    ]
    annex = [
        [
            *furniture,
            (53, 70, "ANEXO III (Mecanismo de Pagos)", "tibo", 12),
            (53, 120, f"Texto mock del anexo, hoja {n}.", "tiro", 12),
            foot(n + 4),
        ]
        for n in (1, 2, 3)
    ]
    return _pdf([cover, contents, art7, art10, *annex], 612, 792)


# --- VL form ---------------------------------------------------------------------------
def test_vl_special_conditions_paragraphs_and_items_get_relative_keys() -> None:
    drafts = _split(vl_mock_pdf(), EN, "en")
    assert [d.clause_no for d in drafts] == [
        "SC1",
        "SC1.1",
        "SC1.2",
        "SC4",
        "SC4.1",
        "SC4.2",
        "SC4.3",
        "SC4.18",
        "SC4.18(a)",
        "SC4.18(b)",
    ]


def test_vl_contents_citations_part_titles_and_page_numbers_are_not_clauses() -> None:
    by_no = _by_no(_split(vl_mock_pdf(), EN, "en"))
    assert "~" not in "".join(by_no)
    assert by_no["SC1"].page_from == 3 and by_no["SC4"].page_from == 4
    sc4 = by_no["SC4"].text
    assert "Part A: Mock Incentive Payments" in sc4  # a title without a number stays text
    assert "Part J of special condition 3" in by_no["SC4.3"].text
    assert all("Contents" not in d.text and ". . ." not in d.text for d in by_no.values())
    assert not any(d.text.strip().endswith("\n4") for d in by_no.values())


def test_vl_deeper_item_stays_in_the_text_of_its_parent_item() -> None:
    by_no = _by_no(_split(vl_mock_pdf(), EN, "en"))
    assert "a deeper made-up item" in by_no["SC4.18(a)"].text
    assert "a deeper made-up item" not in by_no["SC4.18(b)"].text
    assert by_no["SC4.18"].text.startswith("18.")
    assert "the mock capacity" not in by_no["SC4.18"].text


# --- AT form ---------------------------------------------------------------------------
def test_at_numeric_article_headings_sections_and_items() -> None:
    drafts = _split(at_mock_pdf(), ES, "es")
    assert [d.clause_no for d in drafts] == [
        "7",
        "7.1",
        "7.1(a)",
        "7.1(b)",
        "7.1(c)",
        "7.1(d)",
        "10",
        "10.1",
        "10.1(k)",
        "10.1(l)",
        "10.1(m)",
        "Anexo III",  # kept once from the repeated annex header
    ]


def test_at_contents_page_and_running_headers_make_no_clauses_or_duplicates() -> None:
    drafts = _split(at_mock_pdf(), ES, "es")
    by_no = _by_no(drafts)
    assert not any("~" in d.clause_no for d in drafts)
    assert by_no["7"].page_from == 3  # not the contents page
    joined = "\n".join(d.text for d in drafts)
    assert "Modelo de Contrato" not in joined and "Versión del" not in joined
    assert "Página" not in joined
    # The annex title repeats on every annex page; only its first occurrence is a title. The
    # earlier "no Anexo clause" expectation dropped the real annex heading (Verifier finding).
    assert [d.clause_no for d in drafts if d.clause_no.startswith("Anexo")] == ["Anexo III"]
    assert "Mecanismo de Pagos" not in by_no["10.1(m)"].text
    assert "\n".join(d.text for d in drafts).count("Mecanismo de Pagos") == 1
    assert "Mecanismo de Pagos" in by_no["Anexo III"].text


def test_at_deeper_item_stays_in_parent_item_text() -> None:
    by_no = _by_no(_split(at_mock_pdf(), ES, "es"))
    assert "un caso mock más profundo" in by_no["7.1(b)"].text
    assert "7.1(i)" not in by_no
    assert by_no["10.1(m)"].text.startswith("(m) la última regla mock")


def test_body_page_full_of_integer_table_cells_is_not_a_contents_page(
    caplog: pytest.LogCaptureFixture,
) -> None:
    table: list[Item] = [
        (53, 90, "7", "tibo", 14),
        (82, 90, "OPERACIÓN COMERCIAL MOCK", "tibo", 14),
        (53, 120, "7.1", "tibo", 12),
        (82, 120, "Tabla mock", "tibo", 12),
    ]
    for row in range(12):
        table.append((53, 150 + row * 14, str(10 + row * 7), "tiro", 11))
    table.append((53, 300, "Fin de la tabla mock.", "tiro", 12))
    cover: list[Item] = [(53, 200, "MOCK Contrato de ejemplo", "tibo", 20)]
    with caplog.at_level("INFO", logger="covlens.ingest.clauses"):
        drafts = _split(_pdf([cover, table], 612, 792), ES, "es")
    by_no = _by_no(drafts)
    assert list(by_no) == ["7", "7.1"]
    assert "Fin de la tabla mock." in by_no["7.1"].text
    assert "17" in by_no["7.1"].text.split()
    assert "contents page" not in caplog.text


def test_skipped_contents_page_is_logged_with_page_and_reason(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level("INFO", logger="covlens.ingest.clauses"):
        _split(at_mock_pdf(), ES, "es")
    assert "skipped page 2 as contents page" in caplog.text


def test_one_misaligned_item_does_not_hide_the_other_items() -> None:
    pages: list[list[Item]] = [
        [
            (72, 80, "Special Condition 4: Mock Availability Incentive", "tibo", 12),
            (72, 120, "18.", "tiro", 12),
            (72, 150, "Mock availability is the hourly figure, where:", "tiro", 12),
            (100, 190, "(a)", "tiro", 12),
            (100, 210, "the first mock item;", "tiro", 12),
            (100, 250, "(b)", "tiro", 12),
            (100, 270, "the second mock item;", "tiro", 12),
            (80, 310, "(c)", "tiro", 12),
            (80, 330, "a stray, slightly left mock item;", "tiro", 12),
            (100, 370, "(d)", "tiro", 12),
            (100, 390, "the fourth mock item.", "tiro", 12),
        ]
    ]
    drafts = _split(_pdf(pages, 595, 842), EN, "en")
    assert [d.clause_no for d in drafts] == [
        "SC4",
        "SC4.18",
        "SC4.18(a)",
        "SC4.18(b)",
        "SC4.18(c)",
        "SC4.18(d)",
    ]


# --- keys shared with references and search -----------------------------------------------
@pytest.mark.parametrize(
    ("matched", "expected"),
    [
        ("Special Condition 4", "SC4"),
        ("special condition 4a", "SC4A"),
        ("SC4.18(A)", "SC4.18(a)"),
        ("sc4a.18", "SC4A.18"),
    ],
)
def test_special_condition_keys(matched: str, expected: str) -> None:
    assert normalize_clause_no(matched) == expected


def test_references_use_the_paragraph_keys_of_the_splitter() -> None:
    drafts = _split(vl_mock_pdf(), EN, "en")
    by_no = _by_no(drafts)
    assert [r.to_clause_no for r in find_references(by_no["SC1.2"])] == ["SC4.18", "SC4.21"]
    # inside SC4 a bare "paragraph 3" is a paragraph of SC4
    assert [r.to_clause_no for r in find_references(by_no["SC4.18(b)"])] == ["SC4.3"]

    resolved = {(r.from_clause_no, r.to_clause_no): r for r in link_references(drafts)}
    assert resolved[("SC1.2", "SC4.18")].resolved_no == "SC4.18"
    assert resolved[("SC4.18(b)", "SC4.3")].resolved_no == "SC4.3"
    assert resolved[("SC1.2", "SC4.21")].broken is True  # the mock has no paragraph 21


def test_plain_special_condition_mention_links_to_the_condition() -> None:
    drafts = _split(vl_mock_pdf(), EN, "en")
    sc = _by_no(drafts)["SC1"].model_copy(update={"text": "MOCK. As in Special Condition 4, ok."})
    assert [r.to_clause_no for r in find_references(sc)] == ["SC4"]


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("SC4 paragraph 18 Interconnector Outage", ["SC4.18"]),
        ("paragraph 18 of Special Condition 4", ["SC4.18"]),
        ("Special Condition 4 paragraph 18(a)", ["SC4.18(a)"]),
        ("SC4.18(b) and Special Condition 1", ["SC4.18(b)", "SC1"]),
        ("Special Condition SC3", ["SC3"]),
        ("clause 7.1(d)", ["7.1(d)"]),
    ],
)
def test_search_extracts_the_same_keys(query: str, expected: list[str]) -> None:
    assert extract_clause_numbers(query) == expected


def test_search_leaves_paragraph_keys_out_of_the_body_numbers() -> None:
    from covlens.search.hybrid import extract_numbers

    assert extract_numbers("SC4.18(a) availability above 93.4%") == ["93.4%"]
