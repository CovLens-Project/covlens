"""D-36 (2): the `outline` profile for reference documents, AT multi-level numbers (B-02)."""

import io

import docx

from covlens.domain.config import load_project
from covlens.domain.types import DocumentRole
from covlens.ingest.clauses import ClauseDraft, split_clauses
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


def split_docx(paragraphs: list[str], patterns: list, language: str) -> list[ClauseDraft]:  # type: ignore[type-arg]
    document = docx.Document()
    for text in paragraphs:
        document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    return split_clauses(extract_text(buffer.getvalue(), DOCX_MIME), patterns, language)


REFERENCE_EN = [
    "MOCK Guidance cover",
    "3.34 The mock authority may review the mock plan.",
    "As required by Special Condition 6: mock reporting applies.",
    "1.1.2 Mock definitions apply.",
    "(a) first mock item",
    "(b) second mock item",
    "1.1.3(c) mock inline item",
]


def test_outline_profile_splits_dotted_paragraphs_and_items() -> None:
    drafts = split_docx(REFERENCE_EN, VL.patterns_for(DocumentRole.REFERENCE), "en")
    assert [d.clause_no for d in drafts] == ["3.34", "1.1.2", "1.1.2(a)", "1.1.2(b)", "1.1.3(c)"]


def test_special_condition_mention_does_not_become_a_heading_in_reference() -> None:
    paragraphs = ["Special Condition 6: Mock Title", "3.1 mock text"]
    reference = split_docx(paragraphs, VL.patterns_for(DocumentRole.REFERENCE), "en")
    assert [d.clause_no for d in reference] == ["3.1"]
    contract = split_docx(paragraphs, VL.patterns_for(DocumentRole.CONTRACT), "en")
    assert [d.clause_no for d in contract] == ["SC6"]  # no dotted heading in the default set


def test_outline_keys_do_not_collide_with_licence_sc_keys() -> None:
    reference = split_docx(REFERENCE_EN, VL.patterns_for(DocumentRole.REFERENCE), "en")
    assert not any(d.clause_no.startswith("SC") for d in reference)


def test_default_vl_profile_does_not_read_bare_dotted_numbers_as_headings() -> None:
    drafts = split_docx(REFERENCE_EN, VL.patterns_for(DocumentRole.LICENSE), "en")
    assert not any(d.clause_no in {"3.34", "1.1.2"} for d in drafts)  # page fallback instead


def test_outline_profile_works_for_at() -> None:
    paragraphs = ["Portada MOCK", "2.15 texto simulado", "1.1.2 otro texto", "(a) uno", "(b) dos"]
    drafts = split_docx(paragraphs, AT.patterns_for(DocumentRole.REFERENCE), "es")
    assert [d.clause_no for d in drafts] == ["2.15", "1.1.2", "1.1.2(a)", "1.1.2(b)"]


def test_at_multilevel_number_stays_whole_and_items_have_unique_keys() -> None:
    paragraphs = [
        "1.1.1 Primero",
        "(a) uno",
        "(b) dos",
        "1.1.2 Segundo",
        "(a) uno",
        "(b) dos",
        "7.1(d) Retraso",
        "10.1(k) Penalidad",
        "Anexo III",
        "III.1 Seccion",
    ]
    drafts = split_docx(paragraphs, AT.clause_patterns, "es")
    keys = [d.clause_no for d in drafts]
    assert keys == [
        "1.1.1",
        "1.1.1(a)",
        "1.1.1(b)",
        "1.1.2",
        "1.1.2(a)",
        "1.1.2(b)",
        "7.1(d)",
        "10.1(k)",
        "Anexo III",
        "Anexo III.1",
    ]
    assert len(set(keys)) == len(keys)


# I-55: handbooks keep most text in appendices ("Appendix 2", bold "a. Cover" sections).
def _pdf_lines(lines: list[tuple[str, float, bool]]) -> TextExtraction:
    """One page of (text, font size, bold) lines at the body margin, one block per line."""
    blocks = []
    for index, (text, size, bold) in enumerate(lines):
        y = 60.0 + 24 * index
        box = (72.0, y, 72.0 + 6 * len(text), y + size)
        line = TextLine(text=text, bbox=box, font_size=size, bold=bold)
        blocks.append(TextBlock(text=text, bbox=box, font_size=size, bold=bold, lines=[line]))
    page = PageText(number=1, text_extractable=True, width=612, height=792, blocks=blocks)
    return TextExtraction(sha256="0" * 64, mime=PDF_MIME, paginated=True, pages=[page])


HANDBOOK = [
    ("6. Mock submission", 11, True),
    ("Mock body text of the last chapter.", 11, False),
    ("Appendix 1", 14, True),
    ("a. Cover", 11, True),
    ("Mock cover text.", 11, False),
    ("b. Summary", 11, True),
    ("Section b. Summary contains mock text.", 11, False),
    ("Appendix 2", 14, True),
    ("a. Cover", 11, True),
    ("Mock text that refers to Appendix 1 in passing.", 11, False),
]


def test_outline_profile_splits_appendices_and_their_lettered_sections() -> None:
    drafts = split_clauses(_pdf_lines(HANDBOOK), VL.patterns_for(DocumentRole.REFERENCE), "en")
    assert [d.clause_no for d in drafts] == [
        "6",
        "Appendix 1",
        "Appendix 1.a",
        "Appendix 1.b",
        "Appendix 2",
        "Appendix 2.a",
    ]
    assert "Section b. Summary" in drafts[3].text


def test_plain_appendix_and_letter_lines_stay_in_the_text() -> None:
    plain = [
        (text, 11.0, False) if text.startswith(("Appendix", "a.", "b.")) else (text, size, bold)
        for text, size, bold in HANDBOOK
    ]
    drafts = split_clauses(_pdf_lines(plain), VL.patterns_for(DocumentRole.REFERENCE), "en")
    assert [d.clause_no for d in drafts] == ["6"]
    assert "Appendix 2" in drafts[0].text


def test_letter_body_before_its_first_appendix_is_kept_as_a_page_clause() -> None:
    letter = [
        ("Dear mock stakeholder, this letter sets out the mock decision.", 11, False),
        ("Appendix 1: Summary of mock responses", 14, True),
        ("Mock response text.", 11, False),
    ]
    drafts = split_clauses(_pdf_lines(letter), VL.patterns_for(DocumentRole.REFERENCE), "en")
    assert [d.clause_no for d in drafts] == ["p1", "Appendix 1"]
    assert "mock decision" in drafts[0].text


def test_cover_text_before_a_numbered_first_heading_is_still_dropped() -> None:
    lines = [("Mock handbook cover", 11, False), *HANDBOOK]
    drafts = split_clauses(_pdf_lines(lines), VL.patterns_for(DocumentRole.REFERENCE), "en")
    assert drafts[0].clause_no == "6"
    assert all("Mock handbook cover" not in d.text for d in drafts)
