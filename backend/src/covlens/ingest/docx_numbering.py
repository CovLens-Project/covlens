"""Restore the numbers Word shows for automatically numbered paragraphs.

Contract text keeps its clause numbers in numbering.xml, not in the paragraph
text, so plain text extraction loses them (ECMA-376 17.9).
"""

import logging
from dataclasses import dataclass, field
from typing import Any

from docx.oxml.ns import qn

logger = logging.getLogger(__name__)

_ROMAN = (
    (1000, "m"),
    (900, "cm"),
    (500, "d"),
    (400, "cd"),
    (100, "c"),
    (90, "xc"),
    (50, "l"),
    (40, "xl"),
    (10, "x"),
    (9, "ix"),
    (5, "v"),
    (4, "iv"),
    (1, "i"),
)


@dataclass(frozen=True)
class _Level:
    start: int
    num_fmt: str
    text: str
    p_style: str | None


@dataclass(frozen=True)
class _StyleNumbering:
    based_on: str | None
    num_id: str | None
    ilvl: int | None


@dataclass
class _NumDef:
    abstract_id: str
    start_overrides: dict[int, int] = field(default_factory=dict)


def already_numbered(text: str, label: str) -> bool:
    """True when the text already begins with this number as a separate token.

    `1` must not match `10 días` or `1.5 ...`, so what follows has to be the end,
    whitespace or punctuation (a trailing dot in the label needs whitespace).
    """
    stripped = text.lstrip()
    if not stripped.startswith(label):
        return False
    rest = stripped[len(label) :]
    if not rest:
        return True
    nxt = rest[0]
    if nxt.isspace():
        return True
    if label.endswith("."):
        return False
    return not (nxt.isalnum() or nxt == ".")


def _val(element: Any, tag: str) -> str | None:
    child = element.find(qn(tag))
    return None if child is None else child.get(qn("w:val"))


def _int_or_none(raw: str | None) -> int | None:
    try:
        return None if raw is None else int(raw)
    except ValueError:
        return None


def _format_number(value: int, num_fmt: str) -> str:
    if num_fmt == "lowerLetter" or num_fmt == "upperLetter":
        # Word repeats the letter after z: aa, bb, ...
        letter = chr(ord("a") + (value - 1) % 26) * (1 + (value - 1) // 26)
        return letter if num_fmt == "lowerLetter" else letter.upper()
    if num_fmt == "lowerRoman" or num_fmt == "upperRoman":
        remaining, out = value, ""
        for size, symbol in _ROMAN:
            while remaining >= size:
                out += symbol
                remaining -= size
        return out if num_fmt == "lowerRoman" else out.upper()
    if num_fmt == "decimalZero":
        return f"{value:02d}"
    return str(value)


class DocxNumbering:
    """Tracks list counters while paragraphs are visited in document order."""

    def __init__(self, numbering: Any | None, styles: Any | None) -> None:
        self._abstract: dict[str, dict[int, _Level]] = {}
        self._nums: dict[str, _NumDef] = {}
        self._styles: dict[str, _StyleNumbering] = {}
        # Word counts per abstractNum: numIds sharing one continue each other (17.9.15).
        self._counters: dict[str, dict[int, int]] = {}
        self._seen_nums: set[str] = set()
        if numbering is not None:
            self._read_numbering(numbering)
        if styles is not None:
            self._read_styles(styles)

    def _read_numbering(self, root: Any) -> None:
        for abstract in root.iterchildren(qn("w:abstractNum")):
            levels: dict[int, _Level] = {}
            for lvl in abstract.iterchildren(qn("w:lvl")):
                ilvl = _int_or_none(lvl.get(qn("w:ilvl")))
                if ilvl is None:
                    continue
                levels[ilvl] = _Level(
                    start=_int_or_none(_val(lvl, "w:start")) or 1,
                    num_fmt=_val(lvl, "w:numFmt") or "decimal",
                    text=_val(lvl, "w:lvlText") or "",
                    p_style=_val(lvl, "w:pStyle"),
                )
            self._abstract[abstract.get(qn("w:abstractNumId"))] = levels
        for num in root.iterchildren(qn("w:num")):
            abstract_id = _val(num, "w:abstractNumId")
            num_id = num.get(qn("w:numId"))
            if abstract_id is None or num_id is None:
                continue
            definition = _NumDef(abstract_id)
            for override in num.iterchildren(qn("w:lvlOverride")):
                ilvl = _int_or_none(override.get(qn("w:ilvl")))
                start = _int_or_none(_val(override, "w:startOverride"))
                if ilvl is not None and start is not None:
                    definition.start_overrides[ilvl] = start
            self._nums[num_id] = definition

    def _read_styles(self, root: Any) -> None:
        for style in root.iterchildren(qn("w:style")):
            style_id = style.get(qn("w:styleId"))
            if style_id is None:
                continue
            ppr = style.find(qn("w:pPr"))
            numpr = None if ppr is None else ppr.find(qn("w:numPr"))
            self._styles[style_id] = _StyleNumbering(
                based_on=_val(style, "w:basedOn"),
                num_id=None if numpr is None else _val(numpr, "w:numId"),
                ilvl=None if numpr is None else _int_or_none(_val(numpr, "w:ilvl")),
            )

    def _style_chain(self, style_id: str | None) -> list[str]:
        chain: list[str] = []
        while style_id is not None and style_id in self._styles and style_id not in chain:
            chain.append(style_id)
            style_id = self._styles[style_id].based_on
        return chain

    def _level_linked_to_style(self, abstract_id: str, chain: list[str]) -> int | None:
        levels = self._abstract.get(abstract_id, {})
        for style_id in chain:
            for ilvl, level in sorted(levels.items()):
                if level.p_style == style_id:
                    return ilvl
        return None

    def _numbering_of(self, paragraph: Any) -> tuple[str, int] | None:
        ppr = paragraph.find(qn("w:pPr"))
        direct = None if ppr is None else ppr.find(qn("w:numPr"))
        direct_id = None if direct is None else _val(direct, "w:numId")
        direct_ilvl = None if direct is None else _int_or_none(_val(direct, "w:ilvl"))
        if direct_id == "0":
            return None
        raw_ilvl = None if direct is None else _val(direct, "w:ilvl")
        if raw_ilvl is not None and direct_ilvl is None:
            logger.debug("numbering: non-integer ilvl %r ignored", raw_ilvl)
            return None

        chain = self._style_chain(None if ppr is None else _val(ppr, "w:pStyle"))
        style_id: str | None = None
        style_ilvl: int | None = None
        for name in chain:
            if self._styles[name].num_id is not None:
                style_id = self._styles[name].num_id
                style_ilvl = self._styles[name].ilvl
                break
        num_id = direct_id or style_id
        if num_id is None or num_id == "0":
            return None
        definition = self._nums.get(num_id)
        if definition is None:
            logger.debug("numbering: numId %s has no w:num definition", num_id)
            return None
        ilvl = direct_ilvl
        if ilvl is None:
            ilvl = style_ilvl
        if ilvl is None:
            ilvl = self._level_linked_to_style(definition.abstract_id, chain)
        return num_id, 0 if ilvl is None else ilvl

    def label(self, paragraph: Any) -> str | None:
        """Advance the counters for this paragraph and return its visible number."""
        found = self._numbering_of(paragraph)
        if found is None:
            return None
        num_id, ilvl = found
        definition = self._nums[num_id]
        levels = self._abstract.get(definition.abstract_id, {})
        if ilvl not in levels:
            logger.debug(
                "numbering: abstractNum %s has no level %s (numId %s)",
                definition.abstract_id,
                ilvl,
                num_id,
            )
            return None

        def start_of(level: int) -> int:
            return definition.start_overrides.get(level, levels[level].start)

        counters = self._counters.setdefault(definition.abstract_id, {})
        if num_id not in self._seen_nums:
            self._seen_nums.add(num_id)
            # First use of a numId restarts only the overridden levels at this
            # paragraph's level or deeper. Shallower counters belong to the shared
            # abstractNum and stay (a clause counter must survive a sibling numId).
            for level_no, start in sorted(definition.start_overrides.items()):
                if level_no < ilvl:
                    continue
                if level_no == ilvl:
                    counters[level_no] = start - 1
                else:
                    counters.pop(level_no, None)
        counters[ilvl] = counters[ilvl] + 1 if ilvl in counters else start_of(ilvl)
        for deeper in [k for k in counters if k > ilvl]:
            del counters[deeper]

        level = levels[ilvl]
        if level.num_fmt in ("bullet", "none"):
            return None
        text = level.text
        for ref in range(1, 10):
            token = f"%{ref}"
            if token not in text:
                continue
            ref_level = ref - 1
            if ref_level not in levels:
                continue
            value = counters.get(ref_level, start_of(ref_level))
            text = text.replace(token, _format_number(value, levels[ref_level].num_fmt))
        return text or None
