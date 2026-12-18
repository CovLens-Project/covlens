"""Clause splitting, body hash, version diff, storage (03 §4.2 `index_clauses`, 04 §2.2). B-02.

Splitting reads the line cues that B-01 keeps in `TextExtraction` (bold, font size, indent)
so that a reference inside a sentence ("as set out in Clause 10.1(k)") is not mistaken for
the start of a clause (I-26).
"""

import hashlib
import logging
import re
import statistics
import unicodedata
import uuid
from collections import Counter
from dataclasses import dataclass

from pydantic import BaseModel
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models.documents import Clause
from covlens.domain.config import ClausePattern, DefinitionPattern
from covlens.ingest.text import PageText, TextExtraction, TextLine

logger = logging.getLogger(__name__)

# A heading must be this much larger than the median line to count as "larger".
_LARGER_FONT_RATIO = 1.1
# A heading sitting this many points left of the median line start counts as "outdented".
_INDENT_TOLERANCE_PT = 3.0
# Page furniture lives in the outer bands of the page.
_MARGIN_BAND = 0.07

# "Clause 7 ........ 12" or "Clause 7 Definitions    12": table of contents entry.
_TOC_LINE = re.compile(r"(?:\.{2,}|…|\s{3,}|\t)\s*[0-9]{1,4}\s*$")
_PAGE_NUMBER_LINE = re.compile(
    r"^\W*(?:(?:page|p\.|pág\.?|página)\s*)?[0-9]{1,4}(?:\s*(?:of|de|/)\s*[0-9]{1,4})?\W*$",
    re.IGNORECASE,
)
# A bare number or "(a)" that is a heading must be left-aligned with its siblings; a line this
# far right of the first one in the document is a deeper level and stays in the parent's text.
_DEPTH_TOLERANCE_PT = 10.0
# A line repeated this often at the same place, with this much text, is page furniture.
_RUNNING_LINE_PAGES = 3
_RUNNING_LINE_MIN_CHARS = 12
# Without a contents header ("CLÁUSULAS", "CONTENTS"), a page is a contents page only when
# this share of its lines, and at least this many, are number lines that fit a clause pattern:
# dotted numbers ("7.1"), "Special Condition N", or dot-leader entries. In the model contract
# the contents pages are runs of dotted numbers alone on a line, 20+ per page; a body page
# has a handful of those at most. A bare integer is never counted: table cells are integers,
# and a body page full of figures must not vanish as a contents page.
_TOC_SHARE = 0.5
# Contents pages of the model contract carry the page number as a separate integer line at the
# right edge, never at the end of the entry line (D-30). Such a page is a contents page when its
# right-edge integers are about as many as its number lines on the left (one per entry).
_TOC_PAGE_NUMBER_X = 0.6  # share of the page width from which an integer line is a page number
_TOC_COUNT_TOLERANCE = 0.25  # allowed relative gap between the two counts
_TOC_MIN_DOTTED_SHARE = (
    0.25  # left number lines that are not bare integers ("7.1"); tables have none
)
# Left edge of the right-hand column is found from the connector lines; this much slack around it.
_COLUMN_TOLERANCE_PT = 3.0
# A term wrapped over more lines than this is not a term.
_MAX_TERM_LINES = 4
# Roman numerals that are also letters: alphabetic only right after the previous letter's
# predecessor ("(h)" then "(i)"), else a roman numeral item that stays in its parent's text.
_AMBIGUOUS_ROMAN = {"(i)": "h", "(v)": "u", "(x)": "w"}
_TOC_MIN_LINES = 4
_INTEGER_ONLY = re.compile(r"\W*[0-9]+\W*$")
_PAGE_NUMBER_ONLY = re.compile(r"[0-9]{1,4}$")
# A contents header may carry more words ("Table of Contents - Special conditions").
_TOC_HEADER = re.compile(
    r"^(?:(?:table of contents|contents|[ií]ndice)\b.*|cl[aá]usulas(?:\s+[0-9]{1,3})?)$", re.I
)
_DIGITS = re.compile(r"[0-9]+")
_WHITESPACE = re.compile(r"\s+")
_NUMBER_KEYWORDS = {"clause", "clausula"}  # clause_no is the bare number for these
_SPECIAL_CONDITION = re.compile(r"special\s+condition\s*([0-9].*)$", re.I)
_TRAILING_SUB_ITEMS = re.compile(r"(?:\([A-Za-z]\))+$")
_LETTERED_TITLE = re.compile(r"[a-z]\.")


# D-31: a clause whose text beyond its heading has at most this many non-space characters is a
# title-only parent. Its one-line text loses semantic queries to the paragraphs below it.
HEADING_ONLY_MAX_EXTRA_CHARS = 0
_KEY_BOUNDARY = ".(:"
# A document without any heading is indexed in pieces of about this many characters when it
# has no pages to cut on (DOCX). Matches the order of magnitude of one printed page.
_PAGE_FALLBACK_CHARS = 3000


def is_heading_only(heading: str | None, text: str) -> bool:
    """True when the clause text holds nothing beyond its heading (D-31)."""
    heading = (heading or "").strip()
    rest = text.strip().replace(heading, "", 1) if heading else text.strip()
    return len("".join(rest.split())) <= HEADING_ONLY_MAX_EXTRA_CHARS


def parent_key(key: str, keys: set[str]) -> str | None:
    """Longest other key that `key` extends at a `.`, `(` or `:` boundary (SC4 is not SC40)."""
    best: str | None = None
    for other in keys:
        n = len(other)
        if (
            0 < n < len(key)
            and key.startswith(other)
            and key[n] in _KEY_BOUNDARY
            and (best is None or n > len(best))
        ):
            best = other
    return best


class ClauseDraft(BaseModel):
    clause_no: str  # normalized, e.g. "10.1(k)", "SC4"; unique within a document
    display_no: str  # as written in the source, e.g. "cláusula10.1(k)"
    heading: str | None  # None for the page-by-page fallback of heading-less documents
    text: str
    text_hash: str
    language: str
    page_from: int | None  # None for DOCX: it has no page information
    page_to: int | None
    bbox: tuple[float, float, float, float] | None  # first line's page, union of its lines
    needs_source_check: bool


class ClauseChange(BaseModel):
    old: ClauseDraft
    new: ClauseDraft


class VersionDiff(BaseModel):
    added: list[ClauseDraft]  # only in the new version
    removed: list[ClauseDraft]  # only in the old version
    modified: list[ClauseChange]  # same clause_no, different text_hash
    unchanged: list[ClauseDraft]  # new-version drafts


def _strip_accents(value: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", value) if not unicodedata.combining(c))


def normalize_clause_no(matched: str) -> str:
    """Canonical clause number from the text a clause pattern matched.

    One rule so that splitting and cross-reference linking (B-03) agree on keys:
    "Clause 7.1(d)", "cláusula10.1(k)" and a bare "7.1(d)" become the bare number
    "7.1(d)"; every other kind keeps its keyword, without accents, with its number joined
    as written ("SC 4" and "Special Condition 4" -> "SC4", "Condition 3", "Articulo 5",
    "Anexo III"). A paragraph of a special condition is "SC4.18", its item "SC4.18(a)".
    """
    text = unicodedata.normalize("NFC", matched).strip()
    if _LETTERED_TITLE.fullmatch(text):
        return text[0]  # "a." section title, keyed under its appendix
    special = _SPECIAL_CONDITION.match(text)
    if special is not None:
        text = f"SC{special.group(1)}"
    keyword_match = re.match(r"[^\W0-9_]+", text)
    keyword = keyword_match.group(0) if keyword_match else ""
    number = _WHITESPACE.sub("", text[len(keyword) :])
    folded = _strip_accents(keyword).lower()

    if folded == "anexo":
        return f"Anexo {number.upper()}"
    if re.fullmatch(r"[IVXL]+", keyword) and number.startswith("."):
        return f"{keyword}{number}"  # annex section "III.1", keyed under its annex
    number = re.sub(r"\(([A-Za-z])\)", lambda m: f"({m.group(1).lower()})", number)
    if not folded or folded in _NUMBER_KEYWORDS:
        return number
    if folded == "sc":
        # "4a.18(b)": only the condition's own letter is upper case
        head = re.match(r"[0-9]+[A-Za-z]?", number)
        cut = head.end() if head else 0
        return f"SC{number[:cut].upper()}{number[cut:]}"
    if folded.startswith("paragraph"):
        return f"Paragraph {number}"
    return f"{folded.capitalize()} {number}"


_PARA_ITEM = r"[0-9]+(?:\([A-Za-z]\))*"
_PARA_LIST = (
    rf"{_PARA_ITEM}(?:\s+(?:and|or)\s+{_PARA_ITEM}"
    r"|\s*,\s*(?:(?:and|or)\s+)?[0-9]+(?:\([A-Za-z]\))+)*"
)
_CONDITION = r"(?:special\s+conditions?|SC)\s*(?P<cond>[0-9]+[A-Za-z]?)"
_PARAGRAPH_OF_CONDITION = re.compile(
    rf"\bparagraphs?\s+(?P<nums>{_PARA_LIST})\s+(?:of|in)\s+(?:the\s+)?{_CONDITION}(?![\w.])",
    re.IGNORECASE,
)
_CONDITION_PARAGRAPH = re.compile(
    rf"(?<![\w.]){_CONDITION}\s*,?\s+paragraphs?\s+(?P<nums>{_PARA_LIST})", re.IGNORECASE
)
_BARE_PARAGRAPH = re.compile(rf"(?<![\w.])paragraphs?\s+(?P<nums>{_PARA_LIST})", re.IGNORECASE)
_PARA_NUMBER = re.compile(_PARA_ITEM)


def special_condition_of(clause_no: str) -> str | None:
    """ "SC4" for "SC4.18(a)": the condition a paragraph key belongs to, if it has one."""
    match = re.match(r"SC[0-9]+[A-Z]?(?=\.|$)", clause_no)
    return match.group(0) if match else None


def find_paragraph_refs(text: str, scope: str | None = None) -> list[tuple[int, int, str, str]]:
    """Paragraph citations as (start, end, raw text, clause_no), paragraphs of a condition.

    "paragraph 18 of Special Condition 4" and "SC4 paragraph 18" give "SC4.18". A bare
    "paragraph 18" belongs to `scope`, the condition the citing clause sits in; without a
    scope it is left to the generic reference rules. The numbering restarts in every
    condition, so a paragraph number alone never names one clause (03 §4.2).
    """
    found: list[tuple[int, int, str, str]] = []

    def add(match: re.Match[str], condition: str) -> None:
        if any(match.start() < e and s < match.end() for s, e, _, _ in found):
            return
        for number in _PARA_NUMBER.findall(match.group("nums")):
            key = normalize_clause_no(f"SC{condition}.{number}")
            found.append((match.start(), match.end(), match.group(0), key))

    for pattern in (_PARAGRAPH_OF_CONDITION, _CONDITION_PARAGRAPH):
        for match in pattern.finditer(text):
            add(match, match.group("cond"))
    if scope is not None:
        for match in _BARE_PARAGRAPH.finditer(text):
            add(match, scope[2:])
    return found


def normalize_for_hash(text: str) -> str:
    """Body text as compared between versions.

    NFC, runs of whitespace collapsed to one space, ends trimmed. A new version often
    re-wraps lines or re-spaces a paragraph without changing a word, and that must not
    make the clause look modified or force a new translation (03 §4.5, D-22). Page
    numbers and running headers are removed before this step, at line level.
    """
    return _WHITESPACE.sub(" ", unicodedata.normalize("NFC", text)).strip()


def hash_clause_text(text: str) -> str:
    return hashlib.sha256(normalize_for_hash(text).encode("utf-8")).hexdigest()


def clause_evidence_id(document_version_id: uuid.UUID, clause_no: str) -> str:
    """Evidence ID of a clause (04 §2.2): `clause:{doc_version}:{clause_no}`."""
    return f"clause:{document_version_id}:{clause_no}"


@dataclass(frozen=True)
class _Line:
    text: str
    page: int
    bbox: tuple[float, float, float, float] | None
    font_size: float | None
    bold: bool | None
    first_in_block: bool
    page_width: float | None = None


@dataclass(frozen=True)
class _Cues:
    body_font_size: float | None
    body_left: float | None
    # Left edge of the first-level items per relative pattern; deeper lines are not headings.
    item_left: dict[str, float]


@dataclass(frozen=True)
class _Hit:
    pattern: ClausePattern
    matched: str
    number: str  # normalized; for a relative pattern only its own part ("18", "(d)")


def _classify(line: _Line, patterns: list[ClausePattern], cues: _Cues) -> _Hit | None:
    """The pattern match that makes `line` a heading, or None. Holds the cue rules."""
    text = line.text
    best: tuple[ClausePattern, re.Match[str]] | None = None
    for pattern in patterns:
        match = pattern.compiled.match(text)
        if match is not None and (best is None or match.end() > best[1].end()):
            best = (pattern, match)
    if best is None or _TOC_LINE.search(text):
        return None
    pattern, match = best
    matched = match.group(0)

    if line.bbox is not None and line.font_size is not None:
        larger = (
            cues.body_font_size is not None
            and line.font_size > cues.body_font_size * _LARGER_FONT_RATIO
        )
        emphatic = bool(line.bold) or larger
        outdented = (
            line.first_in_block
            and cues.body_left is not None
            and line.bbox[0] < cues.body_left - _INDENT_TOLERANCE_PT
        )
        alone = text == matched
        if pattern.cue == "emphasis":
            ok = emphatic
        elif pattern.cue == "standalone":
            ok = bool(line.bold) or alone
        else:
            # A bare number without emphasis is a contents entry or a stray figure.
            ok = emphatic or (outdented and not alone)
        if not ok:
            return None
        left = cues.item_left.get(pattern.name)
        if left is not None and line.bbox[0] > left + _DEPTH_TOLERANCE_PT:
            return None
    elif not line.first_in_block:
        return None

    number = normalize_clause_no(matched)
    number = number.rstrip(".")  # "5." numbered titles and relative paragraphs
    return _Hit(pattern, matched, number)


def is_clause_heading(
    line: _Line, patterns: list[ClausePattern], cues: _Cues
) -> tuple[str, str] | None:
    """Decide whether a line starts a clause; return (matched number text, clause_no).

    The single place that holds the rule. A line is a clause start when all hold:
    1. It begins with a clause pattern match (the match is anchored at the line start,
       so "as set out in Clause 10.1(k)" never qualifies).
    2. It is not a table of contents entry (dot leaders or a trailing page number).
    3. It looks like a heading, as the pattern's `cue` says. PDF lines (they carry
       geometry) need bold, a font size clearly above the median line, or, for the first
       line of a block, a start left of where body lines start. DOCX paragraphs have no
       cues, and a paragraph always starts at its first line, so the paragraph start itself
       is the evidence.
    For a relative pattern the returned number is only its own part; `split_clauses` joins
    it to the parent clause.
    """
    hit = _classify(line, patterns, cues)
    return None if hit is None else (hit.matched, hit.number)


def _is_page_furniture(text: str) -> bool:
    return _PAGE_NUMBER_LINE.match(text) is not None


def _page_lines(page: PageText) -> list[tuple[_Line, TextLine | None]]:
    lines: list[tuple[_Line, TextLine | None]] = []
    for block in page.blocks:
        if block.lines:
            for index, tl in enumerate(block.lines):
                text = unicodedata.normalize("NFC", tl.text).strip()
                if text:
                    line = _Line(
                        text, page.number, tl.bbox, tl.font_size, tl.bold, index == 0, page.width
                    )
                    lines.append((line, tl))
        else:
            for index, part in enumerate(block.text.split("\n")):
                text = unicodedata.normalize("NFC", part).strip()
                if text:
                    line = _Line(
                        text,
                        page.number,
                        block.bbox,
                        block.font_size,
                        block.bold,
                        index == 0,
                        page.width,
                    )
                    lines.append((line, None))
    return lines


def _furniture_signatures(pages: list[PageText]) -> set[str]:
    """Digit-masked texts of margin lines that repeat on at least two pages (running headers)."""
    seen: dict[str, set[int]] = {}
    for page in pages:
        if page.height is None:
            continue
        for block in page.blocks:
            for tl in block.lines:
                if _in_margin_band(tl.bbox, page.height):
                    signature = _DIGITS.sub("#", unicodedata.normalize("NFC", tl.text).strip())
                    seen.setdefault(signature, set()).add(page.number)
    return {sig for sig, numbers in seen.items() if len(numbers) >= 2}


def _in_margin_band(bbox: tuple[float, float, float, float], height: float) -> bool:
    return bbox[1] < height * _MARGIN_BAND or bbox[3] > height * (1 - _MARGIN_BAND)


def _running_lines(pages: list[PageText]) -> set[tuple[str, int]]:
    """(digit-masked text, line top) of lines that repeat at the same place on several pages.

    Running headers ("ANEXO III (…)" on every annex page) are not always inside the margin
    band, and as headings they would repeat a clause number dozens of times. `_body_lines`
    keeps the first occurrence of those that fit a clause pattern: it is the real title.
    """
    seen: dict[tuple[str, int], set[int]] = {}
    for page in pages:
        for block in page.blocks:
            for tl in block.lines:
                text = unicodedata.normalize("NFC", tl.text).strip()
                if len(text) >= _RUNNING_LINE_MIN_CHARS:
                    key = (_DIGITS.sub("#", text), round(tl.bbox[1]))
                    seen.setdefault(key, set()).add(page.number)
    return {key for key, numbers in seen.items() if len(numbers) >= _RUNNING_LINE_PAGES}


def _is_toc_page(
    lines: list[_Line], patterns: list[ClausePattern], cues: _Cues, has_header: bool
) -> bool:
    """A contents page: its lines are mostly numbers alone or dot-leader entries."""
    if not lines:
        return False
    entries = 0
    # A title wrapped over two lines has its leader on the second one; that item counts once.
    open_title = False
    for line in lines:
        starts = any(p.compiled.match(line.text) for p in patterns)
        has_leader = _TOC_LINE.search(line.text) is not None
        leader = starts and has_leader
        if open_title and has_leader and not starts:
            entries += 1
        open_title = starts and not has_leader
        bare = starts and _classify(line, patterns, cues) is None
        bare_number = (
            bare
            and any(p.compiled.fullmatch(line.text) for p in patterns)
            and (has_header or _INTEGER_ONLY.match(line.text) is None)
        )
        if leader or bare_number:
            entries += 1
    if has_header:
        return entries >= 2
    return entries >= _TOC_MIN_LINES and entries / len(lines) >= _TOC_SHARE


def _has_page_number_column(lines: list[_Line], patterns: list[ClausePattern]) -> bool:
    """Right-edge integer lines roughly match the number lines on the left (D-30)."""
    right = left = dotted = 0
    for line in lines:
        if line.bbox is None or line.page_width is None:
            continue
        if line.bbox[0] >= line.page_width * _TOC_PAGE_NUMBER_X:
            right += _PAGE_NUMBER_ONLY.match(line.text) is not None
        elif any(p.compiled.fullmatch(line.text) for p in patterns):
            left += 1
            dotted += _INTEGER_ONLY.match(line.text) is None
    if right < _TOC_MIN_LINES or left == 0:
        return False
    close = abs(right - left) <= _TOC_COUNT_TOLERANCE * max(right, left)
    return close and dotted >= _TOC_MIN_DOTTED_SHARE * left


def _body_lines(
    extraction: TextExtraction, patterns: list[ClausePattern]
) -> list[tuple[int, _Line]]:
    furniture = _furniture_signatures(extraction.pages) if extraction.paginated else set()
    running = _running_lines(extraction.pages) if extraction.paginated else set()
    kept: list[tuple[int, _Line]] = []
    titles_kept: set[tuple[str, int]] = set()
    for page in extraction.pages:
        for line, _ in _page_lines(page):
            if line.bbox is not None:
                masked = _DIGITS.sub("#", line.text)
                key = (masked, round(line.bbox[1]))
                if key in running:
                    is_title = any(p.compiled.match(line.text) for p in patterns)
                    if not is_title or key in titles_kept:
                        continue
                    titles_kept.add(key)
                if (
                    page.height is not None
                    and _in_margin_band(line.bbox, page.height)
                    and (_is_page_furniture(line.text) or masked in furniture)
                ):
                    continue
            kept.append((page.number, line))
    return kept


def _cues(lines: list[_Line], item_left: dict[str, float] | None = None) -> _Cues:
    sizes = [ln.font_size for ln in lines if ln.font_size is not None]
    lefts = [ln.bbox[0] for ln in lines if ln.bbox is not None]
    return _Cues(
        statistics.median(sizes) if sizes else None,
        statistics.median(lefts) if lefts else None,
        item_left or {},
    )


def _without_contents_pages(
    lines: list[tuple[int, _Line]], patterns: list[ClausePattern], paginated: bool
) -> list[_Line]:
    if not paginated:
        return [ln for _, ln in lines]
    cues = _cues([ln for _, ln in lines])
    by_page: dict[int, list[_Line]] = {}
    for number, line in lines:
        by_page.setdefault(number, []).append(line)
    skipped: set[int] = set()
    for number, page_lines in by_page.items():
        has_header = any(_TOC_HEADER.match(ln.text) for ln in page_lines)
        reason = None
        if _is_toc_page(page_lines, patterns, cues, has_header):
            reason = "contents header" if has_header else "mostly clause-number lines"
        elif _has_page_number_column(page_lines, patterns):
            reason = "page-number column"
        if reason is not None:
            skipped.add(number)
            logger.info("skipped page %d as contents page (%s)", number, reason)
    return [ln for number, ln in lines if number not in skipped]


def _first_level_left(
    lines: list[_Line], patterns: list[ClausePattern], cues: _Cues
) -> dict[str, float]:
    """Most common start of each relative pattern's headings: the document's first level.

    The mode, not the minimum: one misaligned line must not push every real item to the right
    of the first level and out of the headings.
    """
    xs: dict[str, Counter[int]] = {}
    for line in lines:
        hit = _classify(line, patterns, cues)
        if (
            hit is not None
            and hit.pattern.parent
            and hit.number not in _AMBIGUOUS_ROMAN
            and line.bbox is not None
        ):
            xs.setdefault(hit.pattern.name, Counter())[round(line.bbox[0])] += 1
    # Ties go to the leftmost position.
    return {
        name: float(min(counter, key=lambda x: (-counter[x], x))) for name, counter in xs.items()
    }


def _descendants(patterns: list[ClausePattern]) -> dict[str, set[str]]:
    """For each pattern, the relative patterns that hang below it, directly or not."""
    below: dict[str, set[str]] = {p.name: set() for p in patterns}
    changed = True
    while changed:
        changed = False
        for p in patterns:
            for parent in p.parent:
                add = {p.name} | below[p.name]
                if not add <= below[parent]:
                    below[parent] |= add
                    changed = True
    return below


def _union(boxes: list[tuple[float, float, float, float]]) -> tuple[float, float, float, float]:
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def split_clauses(
    extraction: TextExtraction,
    patterns: list[ClausePattern],
    language: str,
    definitions: list[DefinitionPattern] | None = None,
) -> list[ClauseDraft]:
    """Split a document into clauses.

    Text before the first heading (cover page, contents) is dropped: it is not a clause
    and has no number to cite. When that first heading is one that never opens a body
    (`keeps_preamble`, "Appendix 1"), the text before it is kept as page clauses instead.
    Duplicate numbers get a `~2`, `~3` suffix so the
    `(document_version_id, clause_no)` key stays unique, and a warning is logged.
    A clause spans from its heading page through the pages without a text layer that
    follow it, so a scanned page inside or after a clause flags `needs_source_check`.
    A clause that `definitions` marks as a definitions clause is split per term (D-30).
    """
    lang_patterns = [p for p in patterns if p.lang == language]
    paginated = extraction.paginated
    lines = _without_contents_pages(
        _body_lines(extraction, lang_patterns), lang_patterns, paginated
    )
    cues = _cues(lines)
    cues = _cues(lines, _first_level_left(lines, lang_patterns, cues))
    below = _descendants(lang_patterns)
    unreadable = {p.number for p in extraction.pages if not p.text_extractable}
    last_page = max((p.number for p in extraction.pages), default=0)

    # Latest heading per pattern: (sequence, clause number). A relative number hangs below
    # the newest of its parents; a new heading cuts off whatever hung below its own kind.
    anchors: dict[str, tuple[int, str]] = {}
    last_letter: dict[tuple[int, str], str] = {}  # newest alphabetic item per parent heading
    definitions = [d for d in definitions or [] if d.lang == language]
    open_definition: tuple[DefinitionPattern, str] | None = None  # (pattern, heading pattern)
    groups: list[tuple[str, str, list[_Line]]] = []
    preamble: list[_Line] = []  # lines before the first heading
    keep_preamble = False
    for line in lines:
        hit = _classify(line, lang_patterns, cues) or _joined_item(
            line, lang_patterns, cues, anchors, last_letter
        )
        if hit is not None and _is_roman_item(hit, anchors, last_letter):
            hit = None  # an item of the item above, kept in its text (D-30)
        if hit is not None and open_definition and open_definition[1] in hit.pattern.parent:
            hit = None  # "(a)" inside a definition belongs to that definition
        clause_no = None if hit is None else _absolute_no(hit, anchors)
        if hit is not None and clause_no is not None:
            parent = _parent_anchor(hit, anchors)
            if parent is not None:
                # "(d)" keeps its letter, "17" its digits: the next sibling must follow it
                last_letter[parent] = hit.number[1:-1] if hit.number.startswith("(") else hit.number
            if not groups:
                keep_preamble = hit.pattern.keeps_preamble
            groups.append((hit.matched, clause_no, [line]))
            for name in below[hit.pattern.name]:
                anchors.pop(name, None)
            anchors[hit.pattern.name] = (len(groups), clause_no)
            open_definition = None
            for definition in definitions:
                if definition.parent_re.fullmatch(clause_no):
                    open_definition = (definition, hit.pattern.name)
                    break
        elif groups:
            groups[-1][2].append(line)
        else:
            preamble.append(line)

    if not groups:
        return _fallback_clauses(lines, language, paginated)
    # A body that runs straight into "Appendix 1" has no heading of its own (I-55).
    lead = _fallback_clauses(preamble, language, paginated) if keep_preamble and preamble else []

    groups = [part for group in groups for part in _split_definitions(group, definitions)]

    drafts: list[ClauseDraft] = lead
    counts: dict[str, int] = {}
    for index, (matched, clause_no, group) in enumerate(groups):
        counts[clause_no] = counts.get(clause_no, 0) + 1
        if counts[clause_no] > 1:
            logger.warning(
                "duplicate clause number %s, occurrence %d", clause_no, counts[clause_no]
            )
            clause_no = f"{clause_no}~{counts[clause_no]}"

        text = _join(group)
        page_from = group[0].page
        page_to = group[-1].page
        if index + 1 < len(groups):
            next_start = groups[index + 1][2][0].page
            limit = next_start - 1 if next_start > page_to else page_to
        else:
            limit = last_page
        while page_to < limit and (page_to + 1) in unreadable:
            page_to += 1

        first_page_boxes = [ln.bbox for ln in group if ln.page == page_from and ln.bbox]
        drafts.append(
            ClauseDraft(
                clause_no=clause_no,
                display_no=matched,
                heading=group[0].text,
                text=text,
                text_hash=hash_clause_text(text),
                language=language,
                page_from=page_from if paginated else None,
                page_to=page_to if paginated else None,
                bbox=_union(first_page_boxes) if first_page_boxes else None,
                needs_source_check=any(n in unreadable for n in range(page_from, page_to + 1)),
            )
        )
    return drafts


def _fallback_clauses(lines: list[_Line], language: str, paginated: bool) -> list[ClauseDraft]:
    """One clause per non-empty page ("p3"), or per ~3000 characters without pages (D-36).

    Used when no heading pattern matches anywhere: dropping everything would leave the
    document unsearchable, while a page still gives a citable place.
    """
    pieces: list[list[_Line]] = []
    if paginated:
        by_page: dict[int, list[_Line]] = {}
        for line in lines:
            by_page.setdefault(line.page, []).append(line)
        pieces = [by_page[number] for number in sorted(by_page)]
    else:
        size = 0
        for line in lines:
            if not pieces or size + len(line.text) > _PAGE_FALLBACK_CHARS:
                pieces.append([])
                size = 0
            pieces[-1].append(line)
            size += len(line.text)

    drafts: list[ClauseDraft] = []
    for index, piece in enumerate(pieces, start=1):
        page = piece[0].page
        key = f"p{page}" if paginated else f"p{index}"
        text = _join(piece)
        boxes = [ln.bbox for ln in piece if ln.bbox]
        drafts.append(
            ClauseDraft(
                clause_no=key,
                display_no=key,
                heading=None,
                text=text,
                text_hash=hash_clause_text(text),
                language=language,
                page_from=page if paginated else None,
                page_to=page if paginated else None,
                bbox=_union(boxes) if boxes else None,
                needs_source_check=False,
            )
        )
    return drafts


def _parent_anchor(hit: _Hit, anchors: dict[str, tuple[int, str]]) -> tuple[int, str] | None:
    parents = [anchors[name] for name in hit.pattern.parent if name in anchors]
    return max(parents) if parents else None


def _absolute_no(hit: _Hit, anchors: dict[str, tuple[int, str]]) -> str | None:
    if not hit.pattern.parent:
        return hit.number
    parent = _parent_anchor(hit, anchors)
    if parent is None:
        return None  # a "(a)" before any clause it could belong to is plain text
    base = _TRAILING_SUB_ITEMS.sub("", parent[1])
    own = base.removeprefix("Anexo ")
    if base != own and hit.number.startswith(f"{own}."):
        return f"Anexo {hit.number}"  # "III.1" already names its annex
    if base != own and re.match(r"[IVXLC]+\.", hit.number):
        return None  # another annex's numeral under this title: no mixed key, stays text
    return base + hit.number if hit.number.startswith("(") else f"{base}.{hit.number}"


def _is_roman_item(
    hit: _Hit, anchors: dict[str, tuple[int, str]], last_letter: dict[tuple[int, str], str]
) -> bool:
    """ "(i)", "(v)", "(x)" that continue no alphabet are roman numerals, not clauses.

    They are letters only straight after "(h)", "(u)", "(w)" of the same parent; a second "(i)"
    under the same parent therefore is a numeral. "(ii)" and the like never match a one-letter
    item pattern, so they stay in the text without help (D-30).
    """
    previous = _AMBIGUOUS_ROMAN.get(hit.number)
    if previous is None or not hit.pattern.parent:
        return False
    parent = _parent_anchor(hit, anchors)
    return parent is None or last_letter.get(parent) != previous


def _joined_item(
    line: _Line,
    patterns: list[ClausePattern],
    cues: _Cues,
    anchors: dict[str, tuple[int, str]],
    last_letter: dict[tuple[int, str], str],
) -> _Hit | None:
    """ "(m) text" or "17. text" on one line: an item only if it is the next sibling, in line.

    A citation in the middle of a paragraph is not at that indent, and it does not follow
    the previous sibling "(l)" or "16" (D-30, I-44).
    """
    if line.bbox is None or not line.first_in_block:
        return None
    for pattern in patterns:
        match = pattern.compiled.match(line.text)
        if not (pattern.parent and pattern.cue == "standalone" and match):
            continue
        left = cues.item_left.get(pattern.name)
        number = normalize_clause_no(match.group(0)).rstrip(".")
        if left is None or abs(line.bbox[0] - left) > _INDENT_TOLERANCE_PT:
            continue
        letter = re.fullmatch(r"\(([a-z])\)", number)
        if letter is not None:
            previous = chr(ord(letter.group(1)) - 1)
        elif number.isdigit() and int(number) > 1:
            previous = str(int(number) - 1)
        else:
            continue
        hit = _Hit(pattern, match.group(0), number)
        parent = _parent_anchor(hit, anchors)
        if parent is not None and last_letter.get(parent) == previous:
            return hit
    return None


def _clean_term(raw: str) -> str:
    text = _WHITESPACE.sub(" ", unicodedata.normalize("NFC", raw)).strip()
    return text.strip('“”"').strip()


_Group = tuple[str, str, list[_Line]]


def _split_definitions(group: _Group, definitions: list[DefinitionPattern]) -> list[_Group]:
    matched, clause_no, lines = group
    for definition in definitions:
        if not definition.parent_re.fullmatch(clause_no):
            continue
        columns = definition.layout == "columns" and all(ln.bbox for ln in lines)
        intro, entries = (
            _columns_entries(lines, definition) if columns else _inline_entries(lines, definition)
        )
        if not entries:
            return [group]
        logger.info("split %s into %d definitions", clause_no, len(entries))
        return [(matched, clause_no, intro)] + [
            (term, f"{clause_no}:{term}", entry_lines) for term, entry_lines in entries
        ]
    return [group]


def _inline_entries(
    lines: list[_Line], definition: DefinitionPattern
) -> tuple[list[_Line], list[tuple[str, list[_Line]]]]:
    intro = lines[:1]
    entries: list[tuple[str, list[_Line]]] = []
    for line in lines[1:]:
        head = definition.entry_re.match(line.text)
        if head is not None:
            entries.append((_clean_term(head.group(1)), [line]))
        elif entries:
            entries[-1][1].append(line)
        else:
            intro.append(line)
    return intro, entries


def _left_of(line: _Line) -> float:
    return line.bbox[0] if line.bbox else 0.0


def _top_of(line: _Line) -> float:
    return line.bbox[1] if line.bbox else 0.0


def _columns_entries(
    lines: list[_Line], definition: DefinitionPattern
) -> tuple[list[_Line], list[tuple[str, list[_Line]]]]:
    """Terms in a left column and definitions in a right one, paired by height (D-30)."""
    connector = definition.connector_re
    starts = [round(_left_of(ln)) for ln in lines[1:] if connector.match(ln.text)]
    if not starts:
        return lines[:1], []
    split_x = Counter(starts).most_common(1)[0][0] - _COLUMN_TOLERANCE_PT

    intro = lines[:1]
    terms: list[list[_Line]] = []  # left-column lines per entry, in reading order
    right_of: list[list[_Line]] = []
    pages = sorted({ln.page for ln in lines[1:]})
    for page in pages:
        on_page = [ln for ln in lines[1:] if ln.page == page]
        left = sorted((ln for ln in on_page if _left_of(ln) < split_x), key=lambda ln: _top_of(ln))
        right = sorted(
            (ln for ln in on_page if _left_of(ln) >= split_x), key=lambda ln: _top_of(ln)
        )
        before = len(terms)  # entries of earlier pages
        starts_here: list[tuple[float, int]] = []  # (top, entry index) of this page
        unclosed = False
        for ln in left:
            if unclosed and terms:
                terms[-1].append(ln)
            elif definition.term_start_re.match(ln.text):
                terms.append([ln])
                right_of.append([])
                starts_here.append((_top_of(ln), len(terms) - 1))
            elif terms:
                terms[-1].append(ln)
            else:
                intro.append(ln)
                continue
            joined = " ".join(t.text for t in terms[-1])
            unclosed = definition.term_re.match(joined) is None and len(terms[-1]) < _MAX_TERM_LINES
        for ln in right:
            owner = [i for top, i in starts_here if top <= _top_of(ln) + _COLUMN_TOLERANCE_PT]
            if owner:
                right_of[owner[-1]].append(ln)
            elif before:
                right_of[before - 1].append(ln)  # continues the entry of the previous page
            else:
                intro.append(ln)

    entries: list[tuple[str, list[_Line]]] = []
    for term_lines, right_lines in zip(terms, right_of, strict=True):
        joined = " ".join(t.text for t in term_lines)
        found = definition.term_re.match(joined)
        entries.append(
            (_clean_term(found.group(1) if found else joined[:80]), term_lines + right_lines)
        )
    return intro, entries


def _join(group: list[_Line]) -> str:
    # Lines of one block are joined by a space, blocks by a newline: the stored text stays
    # readable, and the hash ignores the difference anyway.
    parts: list[str] = []
    for line in group:
        if parts and not line.first_in_block:
            parts[-1] = f"{parts[-1]} {line.text}"
        else:
            parts.append(line.text)
    return "\n".join(parts)


def compare_versions(old: list[ClauseDraft], new: list[ClauseDraft]) -> VersionDiff:
    """Pair clauses of two versions by normalized number (03 §4.2)."""
    old_by_no = {c.clause_no: c for c in old}
    new_by_no = {c.clause_no: c for c in new}
    added = [c for c in new if c.clause_no not in old_by_no]
    removed = [c for c in old if c.clause_no not in new_by_no]
    modified: list[ClauseChange] = []
    unchanged: list[ClauseDraft] = []
    for clause in new:
        before = old_by_no.get(clause.clause_no)
        if before is None:
            continue
        if before.text_hash == clause.text_hash:
            unchanged.append(clause)
        else:
            modified.append(ClauseChange(old=before, new=clause))
    return VersionDiff(added=added, removed=removed, modified=modified, unchanged=unchanged)


async def store_clauses(
    session: AsyncSession, document_version_id: uuid.UUID, drafts: list[ClauseDraft]
) -> list[Clause]:
    """Replace the clauses of one version (idempotent). The caller commits.

    Evidence IDs are derived with `clause_evidence_id`; the table has no column for them.
    """
    await session.execute(delete(Clause).where(Clause.document_version_id == document_version_id))
    rows = [
        Clause(
            document_version_id=document_version_id,
            clause_no=d.clause_no,
            heading=d.heading,
            text=d.text,
            text_hash=d.text_hash,
            language=d.language,
            page_from=d.page_from,
            page_to=d.page_to,
            bbox=list(d.bbox) if d.bbox else None,
            needs_source_check=d.needs_source_check,
        )
        for d in drafts
    ]
    session.add_all(rows)
    await session.flush()
    return rows
