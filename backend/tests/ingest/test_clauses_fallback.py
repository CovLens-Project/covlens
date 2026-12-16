"""D-36: documents without any heading are indexed page by page; a title line is no clause."""

import io

import docx
import pymupdf

from covlens.domain.config import load_project
from covlens.ingest.clauses import ClauseDraft, split_clauses
from covlens.ingest.text import DOCX_MIME, PDF_MIME, extract_text

EN = load_project("vl").clause_patterns
ES = load_project("at").clause_patterns


def pdf(pages: list[list[str]]) -> bytes:
    doc = pymupdf.open()
    for lines in pages:
        page = doc.new_page(width=595, height=842)
        y = 90.0
        for line in lines:
            page.insert_text((90, y), line, fontsize=10, fontname="helv")
            y += 14
    data: bytes = doc.tobytes()
    doc.close()
    return data


def docx_bytes(paragraphs: list[str]) -> bytes:
    document = docx.Document()
    for text in paragraphs:
        document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def split_docx(paragraphs: list[str], patterns: list, language: str) -> list[ClauseDraft]:  # type: ignore[type-arg]
    extraction = extract_text(docx_bytes(paragraphs), DOCX_MIME)
    return split_clauses(extraction, patterns, language)


def test_pdf_without_headings_gets_one_clause_per_nonempty_page() -> None:
    pages = [["mock plain text one", "more mock text"], [], ["mock plain text three"]]
    drafts = split_clauses(extract_text(pdf(pages), PDF_MIME), EN, "en")
    assert [d.clause_no for d in drafts] == ["p1", "p3"]
    assert [(d.page_from, d.page_to) for d in drafts] == [(1, 1), (3, 3)]
    assert all(d.heading is None for d in drafts)
    assert "mock plain text one" in drafts[0].text and "more mock text" in drafts[0].text
    assert drafts[0].bbox is not None


def test_docx_without_headings_is_grouped_by_length_without_page_info() -> None:
    paragraphs = [f"mock paragraph {i} " + "x" * 900 for i in range(7)]
    drafts = split_docx(paragraphs, EN, "en")
    assert [d.clause_no for d in drafts] == ["p1", "p2", "p3"]
    assert all(d.page_from is None and d.page_to is None and d.bbox is None for d in drafts)
    assert "mock paragraph 0" in drafts[0].text and "mock paragraph 6" in drafts[2].text
    assert all(len(d.text) <= 3000 + 100 for d in drafts)


def test_short_docx_without_headings_is_one_piece() -> None:
    drafts = split_docx(["mock one", "mock two"], ES, "es")
    assert [d.clause_no for d in drafts] == ["p1"]


def test_fallback_is_not_used_when_any_heading_matches() -> None:
    drafts = split_docx(["mock cover", "Clause 7.1(d) Delay", "mock body"], EN, "en")
    assert [d.clause_no for d in drafts] == ["7.1(d)"]


def test_empty_document_has_no_clauses() -> None:
    assert split_docx([], EN, "en") == []


def test_first_line_annex_heading_keeps_its_clauses() -> None:
    # A file that starts with its annex heading still indexes that annex; dropping the line
    # would lose every line up to the next heading.
    paragraphs = ["Anexo I", "texto", "(a) uno", "(b) dos", "Anexo II", "(a) dos"]
    drafts = split_docx(paragraphs, ES, "es")
    assert [d.clause_no for d in drafts] == [
        "Anexo I",
        "Anexo I(a)",
        "Anexo I(b)",
        "Anexo II",
        "Anexo II(a)",
    ]


def test_annex_heading_after_the_first_line_is_still_a_clause() -> None:
    paragraphs = ["Portada MOCK", "Anexo III", "(a) uno", "(b) dos"]
    drafts = split_docx(paragraphs, ES, "es")
    assert [d.clause_no for d in drafts] == ["Anexo III", "Anexo III(a)", "Anexo III(b)"]
