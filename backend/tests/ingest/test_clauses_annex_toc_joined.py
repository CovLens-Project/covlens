"""B-02 (I-44): annex items, contents pages with wrapped titles, "17. text" on one line.

The originals are not in the repository; these MOCK files copy only the layout the evaluation
found: where annex titles and items sit, how a contents page wraps its titles, and which
paragraph of a special condition has its number and text on one line.
"""

import io

import docx
import pymupdf

from covlens.domain.config import load_project
from covlens.ingest.clauses import ClauseDraft, split_clauses
from covlens.ingest.text import DOCX_MIME, PDF_MIME, extract_text

EN = load_project("vl").clause_patterns
ES = load_project("at").clause_patterns

Item = tuple[float, float, str, str, float]  # x, y, text, font, size


def _pdf(pages: list[list[Item]], width: float, height: float) -> bytes:
    doc = pymupdf.open()
    for items in pages:
        page = doc.new_page(width=width, height=height)
        for x, y, text, font, size in items:
            page.insert_text((x, y), text, fontsize=size, fontname=font)
    data: bytes = doc.tobytes()
    doc.close()
    return data


def _by_no(drafts: list[ClauseDraft]) -> dict[str, ClauseDraft]:
    return {d.clause_no: d for d in drafts}


def _number(page: int) -> Item:
    return (500, 815, str(page), "tiro", 9)


def _split_pdf(pdf: bytes, patterns: list, language: str) -> list[ClauseDraft]:  # type: ignore[type-arg]
    return split_clauses(extract_text(pdf, PDF_MIME), patterns, language)


def _lines(x: float, start: float, texts: list[str]) -> list[Item]:
    return [(x, start + i * 16, t, "tiro", 12) for i, t in enumerate(texts)]


def at_annex_pdf() -> bytes:
    body: list[Item] = [
        (54, 60, "22.3", "tibo", 12),
        *_lines(54, 80, ["Mock text of the made-up clause."]),
        (54, 120, "(a)", "tibo", 12),
        *_lines(54, 136, ["Mock item a of the clause."]),
        (54, 170, "(b)", "tibo", 12),
        *_lines(54, 186, ["Mock item b of the clause.", "More made-up text in the clause."]),
        _number(1),
    ]
    annex: list[Item] = [
        (280, 83, "Anexo III", "tibo", 14),
        *_lines(54, 120, ["Made-up description of the annex."]),
        (54, 160, "(a)", "tibo", 12),
        *_lines(54, 176, ["Mock annex item a."]),
        (54, 210, "(b)", "tibo", 12),
        *_lines(54, 226, ["Mock annex item b.", "Filler line of the mock annex."]),
        _number(2),
    ]
    return _pdf([body, annex], 595, 842)


def test_annex_items_are_keyed_under_the_annex_not_the_previous_clause() -> None:
    drafts = _by_no(_split_pdf(at_annex_pdf(), ES, "es"))
    assert {"22.3", "22.3(a)", "22.3(b)", "Anexo III", "Anexo III(a)", "Anexo III(b)"} <= set(
        drafts
    )
    assert "Mock annex item a." in drafts["Anexo III(a)"].text
    assert "annex" not in drafts["22.3(b)"].text


def test_centered_annex_title_is_a_heading() -> None:
    drafts = _by_no(_split_pdf(at_annex_pdf(), ES, "es"))
    assert drafts["Anexo III"].heading == "Anexo III"


def test_docx_annex_sections_with_number_in_text_and_items_below_them() -> None:
    document = docx.Document()
    for text in [
        "Anexo I Descripción del proyecto",
        "Texto inventado del anexo.",
        "Anexo III Mecanismo de Pago",
        "III.1Términos definidos",
        "(a) primer elemento",
        "(b) segundo elemento",
        "III.2Precio Inicial",
        "Texto inventado del precio.",
    ]:
        document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    drafts = _by_no(split_clauses(extract_text(buffer.getvalue(), DOCX_MIME), ES, "es"))
    assert {
        "Anexo I",
        "Anexo III",
        "Anexo III.1",
        "Anexo III.1(a)",
        "Anexo III.1(b)",
        "Anexo III.2",
    } <= set(drafts)
    assert "Precio" in drafts["Anexo III.2"].text


def _vl_pdf(contents: list[Item]) -> bytes:
    sc1: list[Item] = [
        (72, 80, "Special Condition 1: Mock Definitions", "tibo", 12),
        (72, 120, "1.", "tiro", 12),
        *_lines(72, 140, ["Made-up paragraph one."]),
        (72, 180, "2.", "tiro", 12),
        *_lines(72, 200, ["Made-up paragraph two.", *["Filler body line."] * 40]),
        _number(3),
    ]
    return _pdf([[(72, 120, "MOCK cover", "tibo", 16)], contents, sc1], 595, 842)


def _wrapped_contents() -> list[Item]:
    items: list[Item] = [(72, 60, "Table of Contents – Special conditions", "tiro", 14)]
    y = 90.0
    for n in range(1, 4):  # one-line entries
        items.append((72, y, f"Special Condition {n}: Mock title {'.' * 20} {n + 3}", "tiro", 14))
        y += 20
    for n in range(4, 8):  # titles wrapped: the leader sits on the second line
        items.append((72, y, f"Special Condition {n}: Mock long title", "tiro", 14))
        items.append((72, y + 16, f"Adjustment terms {'.' * 20} {n + 40}", "tiro", 14))
        y += 40
    items.append(_number(2))
    return items


def test_contents_page_with_wrapped_titles_makes_no_clauses() -> None:
    drafts = _by_no(_split_pdf(_vl_pdf(_wrapped_contents()), EN, "en"))
    assert set(drafts) == {"SC1", "SC1.1", "SC1.2"}


def test_wrapped_titles_are_counted_without_a_header() -> None:
    contents = [it for it in _wrapped_contents() if not it[2].startswith("Table")]
    drafts = _by_no(_split_pdf(_vl_pdf(contents), EN, "en"))
    assert set(drafts) == {"SC1", "SC1.1", "SC1.2"}


def test_body_page_starting_like_prose_is_not_skipped() -> None:
    body: list[Item] = [
        (72, 80, "Special Condition 5: Mock Heading", "tibo", 12),
        (72, 110, "1.", "tiro", 12),
        (72, 130, "Contents of the made-up notice are listed below.", "tiro", 12),
        (72, 150, "Special Condition 4 applies.", "tiro", 12),
        _number(3),
    ]
    drafts = _by_no(_split_pdf(_pdf([body], 595, 842), EN, "en"))
    assert set(drafts) == {"SC5", "SC5.1"}


def test_paragraph_with_number_and_text_on_one_line_is_a_paragraph() -> None:
    items: list[Item] = [(72, 60, "Special Condition 3: Mock Calculation", "tibo", 12)]
    y = 90.0
    for n in (15, 16):
        items += [(72, y, f"{n}.", "tiro", 12), (72, y + 16, f"Made-up text {n}.", "tiro", 12)]
        y += 40
    items += [
        (71, y, "17. The value of the Nominal figure is made up.", "tiro", 12),
        (72, y + 20, "Part D: Calculation of the mock figure", "tiro", 12),
        (72, y + 40, "Continuation text of paragraph 17.", "tiro", 12),
        (72, y + 60, "19.", "tiro", 12),
        (72, y + 76, "Made-up text 19.", "tiro", 12),
        (72, y + 100, "17. A quotation at the line start, not the next sibling.", "tiro", 12),
        _number(3),
    ]
    drafts = _by_no(_split_pdf(_pdf([items], 595, 842), EN, "en"))
    assert {"SC3.15", "SC3.16", "SC3.17", "SC3.19"} <= set(drafts)
    assert "Part D" in drafts["SC3.17"].text
    assert "Made-up text 16." in drafts["SC3.16"].text
    assert "Nominal" not in drafts["SC3.16"].text
    assert "quotation" in drafts["SC3.19"].text  # 17 does not follow 19: stays in text


def _annex_docx(paragraphs: list[str]) -> dict[str, ClauseDraft]:
    document = docx.Document()
    for text in paragraphs:
        document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    return _by_no(split_clauses(extract_text(buffer.getvalue(), DOCX_MIME), ES, "es"))


def test_section_with_another_annex_numeral_makes_no_mixed_key() -> None:
    drafts = _annex_docx(
        ["Anexo I Descripción del proyecto", "III.1Términos definidos", "Texto inventado."]
    )
    assert not [no for no in drafts if "I.III" in no]
    assert "Texto inventado." in drafts["Anexo I"].text


def test_section_numeral_outside_an_annex_makes_no_key() -> None:
    drafts = _annex_docx(["22.3 Cláusula inventada", "III.1Términos definidos", "Texto."])
    assert set(drafts) == {"22.3"}
    assert "III.1" in drafts["22.3"].text
