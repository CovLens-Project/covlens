"""D-36 (2): the `outline` profile for reference documents, AT multi-level numbers (B-02)."""

import io

import docx

from covlens.domain.config import load_project
from covlens.domain.types import DocumentRole
from covlens.ingest.clauses import ClauseDraft, split_clauses
from covlens.ingest.text import DOCX_MIME, extract_text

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
