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
from dataclasses import dataclass

from pydantic import BaseModel
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models.documents import Clause
from covlens.domain.config import ClausePattern
from covlens.ingest.text import PageText, TextExtraction, TextLine

logger = logging.getLogger(__name__)

# A heading must be this much larger than the median line to count as "larger".
_LARGER_FONT_RATIO = 1.1
# A heading sitting this many points left of the median line start counts as "outdented".
_INDENT_TOLERANCE_PT = 3.0
# Page furniture lives in the outer bands of the page.
_MARGIN_BAND = 0.07

# "Clause 7 ........ 12" or "Clause 7 Definitions    12": table of contents entry.
_TOC_LINE = re.compile(r"(?:\.{2,}|…|\s{3,}|\t)\s*\d{1,4}\s*$")
_PAGE_NUMBER_LINE = re.compile(
    r"^\W*(?:(?:page|p\.|pág\.?|página)\s*)?\d{1,4}(?:\s*(?:of|de|/)\s*\d{1,4})?\W*$",
    re.IGNORECASE,
)
_DIGITS = re.compile(r"\d+")
_WHITESPACE = re.compile(r"\s+")
_NUMBER_KEYWORDS = {"clause", "clausula"}  # clause_no is the bare number for these


class ClauseDraft(BaseModel):
    clause_no: str  # normalized, e.g. "10.1(k)", "SC4"; unique within a document
    display_no: str  # as written in the source, e.g. "cláusula10.1(k)"
    heading: str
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
    as written ("SC 4" -> "SC4", "Condition 3", "Articulo 5", "Anexo III").
    """
    text = unicodedata.normalize("NFC", matched).strip()
    keyword_match = re.match(r"[^\W\d_]+", text)
    keyword = keyword_match.group(0) if keyword_match else ""
    number = _WHITESPACE.sub("", text[len(keyword) :])
    folded = _strip_accents(keyword).lower()

    if folded == "anexo":
        return f"Anexo {number.upper()}"
    number = re.sub(r"\(([A-Za-z])\)", lambda m: f"({m.group(1).lower()})", number)
    if not folded or folded in _NUMBER_KEYWORDS:
        return number
    if folded == "sc":
        return f"SC{number.upper()}"
    if folded.startswith("paragraph"):
        return f"Paragraph {number}"
    return f"{folded.capitalize()} {number}"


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


@dataclass(frozen=True)
class _Cues:
    body_font_size: float | None
    body_left: float | None


def is_clause_heading(
    line: _Line, patterns: list[ClausePattern], cues: _Cues
) -> tuple[str, str] | None:
    """Decide whether a line starts a clause; return (matched number text, clause_no).

    The single place that holds the rule. A line is a clause start when all hold:
    1. It begins with a clause pattern match (the match is anchored at the line start,
       so "as set out in Clause 10.1(k)" never qualifies).
    2. It is not a table of contents entry (dot leaders or a trailing page number).
    3. It looks like a heading. PDF lines (they carry geometry) need one cue: bold, a
       font size clearly above the median line, or, for the first line of a block, a start
       left of where body lines start. DOCX paragraphs have no cues, and a paragraph
       always starts at its first line, so the paragraph start itself is the evidence.
    """
    text = line.text
    best: re.Match[str] | None = None
    for pattern in patterns:
        match = pattern.compiled.match(text)
        if match is not None and (best is None or match.end() > best.end()):
            best = match
    if best is None or _TOC_LINE.search(text):
        return None

    if line.bbox is not None and line.font_size is not None:
        larger = (
            cues.body_font_size is not None
            and line.font_size > cues.body_font_size * _LARGER_FONT_RATIO
        )
        outdented = (
            line.first_in_block
            and cues.body_left is not None
            and line.bbox[0] < cues.body_left - _INDENT_TOLERANCE_PT
        )
        if not (line.bold or larger or outdented):
            return None
    elif not line.first_in_block:
        return None

    matched = best.group(0)
    return matched, normalize_clause_no(matched)


def _is_page_furniture(text: str) -> bool:
    return _PAGE_NUMBER_LINE.match(text) is not None


def _page_lines(page: PageText) -> list[tuple[_Line, TextLine | None]]:
    lines: list[tuple[_Line, TextLine | None]] = []
    for block in page.blocks:
        if block.lines:
            for index, tl in enumerate(block.lines):
                text = unicodedata.normalize("NFC", tl.text).strip()
                if text:
                    line = _Line(text, page.number, tl.bbox, tl.font_size, tl.bold, index == 0)
                    lines.append((line, tl))
        else:
            for index, part in enumerate(block.text.split("\n")):
                text = unicodedata.normalize("NFC", part).strip()
                if text:
                    line = _Line(
                        text, page.number, block.bbox, block.font_size, block.bold, index == 0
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


def _body_lines(extraction: TextExtraction) -> list[_Line]:
    furniture = _furniture_signatures(extraction.pages) if extraction.paginated else set()
    kept: list[_Line] = []
    for page in extraction.pages:
        for line, _ in _page_lines(page):
            in_band = (
                line.bbox is not None
                and page.height is not None
                and _in_margin_band(line.bbox, page.height)
            )
            if in_band and (
                _is_page_furniture(line.text) or _DIGITS.sub("#", line.text) in furniture
            ):
                continue
            kept.append(line)
    return kept


def _cues(lines: list[_Line]) -> _Cues:
    sizes = [ln.font_size for ln in lines if ln.font_size is not None]
    lefts = [ln.bbox[0] for ln in lines if ln.bbox is not None]
    return _Cues(
        statistics.median(sizes) if sizes else None,
        statistics.median(lefts) if lefts else None,
    )


def _union(boxes: list[tuple[float, float, float, float]]) -> tuple[float, float, float, float]:
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def split_clauses(
    extraction: TextExtraction, patterns: list[ClausePattern], language: str
) -> list[ClauseDraft]:
    """Split a document into clauses.

    Text before the first heading (cover page, contents) is dropped: it is not a clause
    and has no number to cite. Duplicate numbers get a `~2`, `~3` suffix so the
    `(document_version_id, clause_no)` key stays unique, and a warning is logged.
    A clause spans from its heading page through the pages without a text layer that
    follow it, so a scanned page inside or after a clause flags `needs_source_check`.
    """
    lang_patterns = [p for p in patterns if p.lang == language]
    lines = _body_lines(extraction)
    cues = _cues(lines)
    paginated = extraction.paginated
    unreadable = {p.number for p in extraction.pages if not p.text_extractable}
    last_page = max((p.number for p in extraction.pages), default=0)

    groups: list[tuple[str, str, list[_Line]]] = []
    for line in lines:
        found = is_clause_heading(line, lang_patterns, cues)
        if found is not None:
            groups.append((found[0], found[1], [line]))
        elif groups:
            groups[-1][2].append(line)

    drafts: list[ClauseDraft] = []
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
