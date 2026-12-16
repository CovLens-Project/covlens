import io

import docx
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
        "2. MOCK lista dos",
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
