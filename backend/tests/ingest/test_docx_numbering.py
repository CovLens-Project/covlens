import io
import logging

import docx
import pytest
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from docx.text.paragraph import Paragraph

from covlens.ingest.text import DOCX_MIME, extract_text


def _lvl(ilvl: int, fmt: str, text: str, style: str | None = None) -> str:
    p_style = f'<w:pStyle w:val="{style}"/>' if style else ""
    return (
        f'<w:lvl w:ilvl="{ilvl}"><w:start w:val="1"/><w:numFmt w:val="{fmt}"/>'
        f'{p_style}<w:lvlText w:val="{text}"/></w:lvl>'
    )


def _set_numbering(document: docx.document.Document) -> None:
    root = document.part.numbering_part.element
    for child in list(root):
        root.remove(child)
    abstracts = {
        "6": [
            _lvl(0, "decimal", "%1", "Estilo1"),
            _lvl(1, "decimal", "%1.%2", "Estilo2"),
            _lvl(2, "lowerLetter", "(%3)", "Estilo3"),
            _lvl(3, "lowerRoman", "(%4)", "Estilo4"),
        ],
        "10": [_lvl(0, "decimal", "%1."), _lvl(1, "lowerLetter", "(%2)")],
        "11": [_lvl(0, "bullet", "o")],
    }
    nums = {
        "7": ("6", ""),
        "13": ("10", ""),
        "14": ("10", '<w:lvlOverride w:ilvl="0"><w:startOverride w:val="5"/></w:lvlOverride>'),
        "20": ("11", ""),
    }
    for abstract_id, levels in abstracts.items():
        root.append(
            parse_xml(
                f'<w:abstractNum {nsdecls("w")} w:abstractNumId="{abstract_id}">'
                f"{''.join(levels)}</w:abstractNum>"
            )
        )
    for num_id, (abstract_id, extra) in nums.items():
        root.append(
            parse_xml(
                f'<w:num {nsdecls("w")} w:numId="{num_id}">'
                f'<w:abstractNumId w:val="{abstract_id}"/>{extra}</w:num>'
            )
        )


def _add_style(
    document: docx.document.Document, name: str, num_id: str | None, based_on: str | None = None
) -> None:
    style = document.styles.add_style(name, 1)
    ppr = style.element.get_or_add_pPr()
    if based_on:
        style.base_style = document.styles[based_on]
    if num_id:
        # No ilvl on purpose: it must come from the abstractNum lvl/pStyle link.
        ppr.append(parse_xml(f'<w:numPr {nsdecls("w")}><w:numId w:val="{num_id}"/></w:numPr>'))


def _direct_num(paragraph: Paragraph, num_id: str, ilvl: int | None = None) -> None:
    level = "" if ilvl is None else f'<w:ilvl w:val="{ilvl}"/>'
    paragraph._p.get_or_add_pPr().append(
        parse_xml(f'<w:numPr {nsdecls("w")}>{level}<w:numId w:val="{num_id}"/></w:numPr>')
    )


def _build() -> bytes:
    document = docx.Document()
    _set_numbering(document)
    for name in ("Estilo1", "Estilo2", "Estilo3", "Estilo4"):
        _add_style(document, name, "7")
    _add_style(document, "MOCKSub", None, based_on="Estilo3")

    def add(text: str, style: str | None = None) -> Paragraph:
        return document.add_paragraph(text, style=style)

    add("MOCK OPERACION inventada", "Estilo1")
    add("MOCK Fecha inventada", "Estilo2")
    add("MOCK primera", "Estilo3")
    add("MOCK segunda", "Estilo3")
    add("MOCK romana", "Estilo4")
    add("MOCK otra fecha", "Estilo2")
    add("MOCK reinicia", "Estilo3")
    add("MOCK SEGUNDA CLAUSULA", "Estilo1")
    add("MOCK primera fecha", "Estilo2")
    add("MOCK letra", "Estilo3")
    table = document.add_table(rows=1, cols=1)
    table.cell(0, 0).paragraphs[0].style = document.styles["Estilo2"]
    table.cell(0, 0).paragraphs[0].add_run("MOCK en tabla")
    add("MOCK tras tabla", "Estilo3")
    add("2.3 MOCK ya numerada", "Estilo2")
    add("", "Estilo3")
    add("MOCK hereda estilo", "MOCKSub")
    add("MOCK sin numero")
    _direct_num(add("MOCK lista uno"), "13", 0)
    _direct_num(add("MOCK lista sub"), "13", 1)
    _direct_num(add("MOCK otra lista"), "14", 0)
    _direct_num(add("MOCK lista dos"), "13")
    _direct_num(add("MOCK vineta"), "20", 0)
    _direct_num(add("MOCK cero", "Estilo1"), "0")
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def test_numbers_are_restored_with_levels_restarts_and_lists() -> None:
    texts = [b.text for b in extract_text(_build(), DOCX_MIME).pages[0].blocks]
    assert texts == [
        "1 MOCK OPERACION inventada",
        "1.1 MOCK Fecha inventada",
        "(a) MOCK primera",
        "(b) MOCK segunda",
        "(i) MOCK romana",
        "1.2 MOCK otra fecha",
        "(a) MOCK reinicia",
        "2 MOCK SEGUNDA CLAUSULA",
        "2.1 MOCK primera fecha",
        "(a) MOCK letra",
        "2.2 MOCK en tabla",
        "(a) MOCK tras tabla",
        "2.3 MOCK ya numerada",
        # the level-1 line reset (a); the blank one took (a); this one inherits the Estilo3 link
        "(b) MOCK hereda estilo",
        "MOCK sin numero",
        "1. MOCK lista uno",
        "(a) MOCK lista sub",
        "5. MOCK otra lista",
        "6. MOCK lista dos",
        "MOCK vineta",
        "MOCK cero",
    ]


def test_hardcoded_number_is_not_doubled_but_still_counted() -> None:
    texts = [b.text for b in extract_text(_build(), DOCX_MIME).pages[0].blocks]
    assert "2.3 MOCK ya numerada" in texts
    assert not any(t.startswith("2.3 2.3") for t in texts)


def test_document_without_numbering_is_unchanged(mock_docx: bytes) -> None:
    texts = [b.text for b in extract_text(mock_docx, DOCX_MIME).pages[0].blocks]
    assert texts == [
        "MOCK 제1조 목적과 정의",
        "cláusula 2 — Obligación simulada",
        "Clause 3 third",
    ]


def test_missing_numbering_part_is_tolerated() -> None:
    document = docx.Document()
    document.add_paragraph("MOCK plain")
    part = document.part
    rel_id = next(rid for rid, rel in part.rels.items() if rel.reltype.endswith("/numbering"))
    part.drop_rel(rel_id)
    part.rels.pop(rel_id, None)
    buf = io.BytesIO()
    document.save(buf)
    texts = [b.text for b in extract_text(buf.getvalue(), DOCX_MIME).pages[0].blocks]
    assert texts == ["MOCK plain"]


def _texts(document: docx.document.Document) -> list[str]:
    buf = io.BytesIO()
    document.save(buf)
    return [b.text for b in extract_text(buf.getvalue(), DOCX_MIME).pages[0].blocks]


def _doc_with(abstracts: dict[str, list[str]], nums: dict[str, tuple[str, str]]):  # type: ignore[no-untyped-def]
    document = docx.Document()
    root = document.part.numbering_part.element
    for child in list(root):
        root.remove(child)
    for abstract_id, levels in abstracts.items():
        root.append(
            parse_xml(
                f'<w:abstractNum {nsdecls("w")} w:abstractNumId="{abstract_id}">'
                f"{''.join(levels)}</w:abstractNum>"
            )
        )
    for num_id, (abstract_id, extra) in nums.items():
        root.append(
            parse_xml(
                f'<w:num {nsdecls("w")} w:numId="{num_id}">'
                f'<w:abstractNumId w:val="{abstract_id}"/>{extra}</w:num>'
            )
        )
    return document


_ABS = {"1": [_lvl(0, "decimal", "%1."), _lvl(1, "lowerLetter", "(%2)")]}


def test_numids_sharing_an_abstract_num_continue_counting() -> None:
    document = _doc_with(_ABS, {"1": ("1", ""), "2": ("1", "")})
    _direct_num(document.add_paragraph("MOCK a"), "1", 0)
    _direct_num(document.add_paragraph("MOCK b"), "2", 0)
    _direct_num(document.add_paragraph("MOCK c"), "1", 0)
    assert _texts(document) == ["1. MOCK a", "2. MOCK b", "3. MOCK c"]


def test_start_override_restarts_level_and_below_on_first_use() -> None:
    override = '<w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/></w:lvlOverride>'
    document = _doc_with(_ABS, {"1": ("1", ""), "2": ("1", override)})
    _direct_num(document.add_paragraph("MOCK a"), "1", 0)
    _direct_num(document.add_paragraph("MOCK b"), "1", 0)
    _direct_num(document.add_paragraph("MOCK sub"), "1", 1)
    _direct_num(document.add_paragraph("MOCK c"), "2", 0)
    _direct_num(document.add_paragraph("MOCK d"), "2", 0)
    _direct_num(document.add_paragraph("MOCK sub2"), "2", 1)
    _direct_num(document.add_paragraph("MOCK e"), "1", 0)
    assert _texts(document) == [
        "1. MOCK a",
        "2. MOCK b",
        "(a) MOCK sub",
        "1. MOCK c",
        "2. MOCK d",
        "(a) MOCK sub2",
        "3. MOCK e",
    ]


def test_override_on_deeper_level_keeps_shared_clause_counter() -> None:
    # I-44: numId 38 (overrides on every level) first used at ilvl 2 inside clause 20
    # must not reset the shared level-0 counter that numId 7 drives.
    abstracts = {
        "6": [_lvl(0, "decimal", "%1"), _lvl(1, "decimal", "%1.%2"), _lvl(2, "lowerLetter", "(%3)")]
    }
    every = "".join(
        f'<w:lvlOverride w:ilvl="{i}"><w:startOverride w:val="1"/></w:lvlOverride>'
        for i in range(3)
    )
    document = _doc_with(abstracts, {"7": ("6", ""), "38": ("6", every)})
    for _ in range(19):
        _direct_num(document.add_paragraph("MOCK clause"), "7", 0)
    _direct_num(document.add_paragraph("MOCK c20"), "7", 0)
    _direct_num(document.add_paragraph("MOCK item"), "38", 2)
    _direct_num(document.add_paragraph("MOCK c21"), "7", 0)
    _direct_num(document.add_paragraph("MOCK c22"), "7", 0)
    assert _texts(document)[-4:] == ["20 MOCK c20", "(a) MOCK item", "21 MOCK c21", "22 MOCK c22"]


def test_annex_numids_alternating_on_one_level_restart_at_a() -> None:
    abstracts = {"10": [_lvl(0, "decimal", "%1."), _lvl(1, "lowerLetter", "(%2)")]}

    def override(i: int) -> str:
        return f'<w:lvlOverride w:ilvl="{i}"><w:startOverride w:val="1"/></w:lvlOverride>'

    nums = {"13": ("10", override(1)), "21": ("10", override(1)), "22": ("10", override(1))}
    document = _doc_with(abstracts, nums)
    for num_id in ("13", "13", "21", "13", "22", "22"):
        _direct_num(document.add_paragraph(f"MOCK {num_id}"), num_id, 1)
    assert _texts(document) == [
        "(a) MOCK 13",
        "(b) MOCK 13",
        "(a) MOCK 21",
        "(b) MOCK 13",
        "(a) MOCK 22",
        "(b) MOCK 22",
    ]


@pytest.mark.parametrize(
    ("label", "text", "expected"),
    [
        ("1", "10 días de plazo", "1 10 días de plazo"),
        ("7", "7.1 MOCK texto", "7 7.1 MOCK texto"),
        ("1.", "1.5 MOCK texto", "1. 1.5 MOCK texto"),
        ("1", "1 MOCK ya", "1 MOCK ya"),
        ("1.", "1. MOCK ya", "1. MOCK ya"),
    ],
)
def test_already_numbered_requires_a_token_boundary(label: str, text: str, expected: str) -> None:
    abstracts = {"1": [_lvl(0, "decimal", label.replace("1", "%1").replace("7", "%1"))]}
    document = _doc_with(abstracts, {"1": ("1", "")})
    if label == "7":
        override = '<w:lvlOverride w:ilvl="0"><w:startOverride w:val="7"/></w:lvlOverride>'
        document = _doc_with(abstracts, {"1": ("1", override)})
    _direct_num(document.add_paragraph(text), "1", 0)
    assert _texts(document) == [expected]


def test_broken_references_give_no_number_and_log_debug(
    caplog: pytest.LogCaptureFixture,
) -> None:
    document = _doc_with(_ABS, {"1": ("1", ""), "3": ("99", "")})
    _direct_num(document.add_paragraph("MOCK no num"), "42", 0)
    _direct_num(document.add_paragraph("MOCK no abstract"), "3", 0)
    _direct_num(document.add_paragraph("MOCK bad ilvl"), "1")
    document.paragraphs[2]._p.pPr.numPr.insert(0, parse_xml(f'<w:ilvl {nsdecls("w")} w:val="x"/>'))
    with caplog.at_level(logging.DEBUG, logger="covlens.ingest.docx_numbering"):
        texts = _texts(document)
    assert texts == ["MOCK no num", "MOCK no abstract", "MOCK bad ilvl"]
    assert len(caplog.records) == 3
