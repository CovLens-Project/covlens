"""Defined terms, cross-reference linking, broken references, consistency (03 §4.2, B-03).

Code side only. The Haiku `check_xref` call that reads ambiguous cases is a node (D-03);
what is here is deterministic and explainable, and stays silent when it cannot tell.
"""

import logging
import math
import re
import unicodedata
import uuid
from collections.abc import Sequence

from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models.documents import Clause, ClauseRef
from covlens.ingest.clauses import (
    ClauseDraft,
    find_paragraph_refs,
    is_heading_only,
    normalize_clause_no,
    parent_key,
    special_condition_of,
)

logger = logging.getLogger(__name__)

_DEFINITION_SENTENCE_MAX = 160
# Two reference sentences are "about the same thing" when they share this many keywords.
_MIN_SHARED_KEYWORDS = 2

_NUM = r"\d+(?:\.\d+)*(?:\([A-Za-z]\))*"
# A comma may only continue a list with a number that cannot be a plain quantity
# ("Clause 7.1, 10 days" must not cite clause 10).
_NUM_DOTTED = r"(?:\d+(?:\.\d+)+(?:\([A-Za-z]\))*|\d+(?:\.\d+)*(?:\([A-Za-z]\))+)"
_ROMAN = r"[IVXLivxl]+"


def _list_of(item: str, comma_item: str) -> str:
    word = rf"\s+(?:and|or|y|o|e|&)\s+(?:{item})"
    comma = rf"\s*,\s*(?:(?:and|or|y|o)\s+)?(?:{comma_item})"
    return rf"{item}(?:{word}|{comma})*"


_KEYWORD_REFS = [
    # (keyword group, number-list regex)
    r"(?P<kw>(?i:sub-?clauses?|clauses?|conditions?|paragraphs?|cl[aá]usulas?))\s*(?P<nums>"
    + _list_of(_NUM, _NUM_DOTTED)
    + ")",
    r"(?P<kw>(?i:art[ií]culos?))\s*(?P<nums>" + _list_of(r"\d+", r"\d+") + ")",
    r"(?P<kw>(?i:anexos?))\s+(?P<nums>" + _list_of(_ROMAN, _ROMAN) + ")",
]
# "Condition 80%" and "Condition 93.4 per cent" are quantities, not clause numbers. The
# `\.\d` guard stops backtracking from reading "Condition 93.4%" as clause "93".
_NOT_PERCENT = r"(?!%|\s+per\s?cent\b|\s+percent\b|\.\d)"
# "Special Condition 4" is read by `_SC_PATTERN`, not as a plain "Condition 4".
_REF_PATTERNS = [
    re.compile(r"(?<![\w.])(?<!(?i:special) )" + p + r"(?![\w])" + _NOT_PERCENT)
    for p in _KEYWORD_REFS
]
# "SC4", "SC4.18(a)" and "Special Condition 4" all point into the special condition keys.
_SC_PATTERN = re.compile(
    r"(?<!\w)(?:SC\s?\d+[A-Z]?(?:\.\d+(?:\([A-Za-z]\))*)?|"
    r"Special\s+Conditions?\s+\d+[A-Z]?)(?![\w])",
    re.IGNORECASE,
)
_NUM_FINDER = re.compile(_NUM)
_ROMAN_FINDER = re.compile(_ROMAN)

_SINGULAR = {
    "clauses": "clause",
    "subclause": "clause",
    "subclauses": "clause",
    "sub-clause": "clause",
    "sub-clauses": "clause",
    "conditions": "condition",
    "paragraphs": "paragraph",
    "clausulas": "clausula",
    "articulos": "articulo",
    "anexos": "anexo",
}

_SENTENCE_BREAK = re.compile(r"(?<=[.;:])\s+|\n+")
_WORD = re.compile(r"[^\W\d_]{5,}")

# Quotes that mark a defined term: straight, curly and guillemets.
_TERM = r"[“\"«]([^”\"»\n]{1,60}?)[”\"»]"
_DEFINING_VERB = (
    r"(?:\s*\([^)\n]{0,40}\))?\s*"
    r"(?:shall\s+mean|shall\s+have\s+the\s+meaning|has\s+the\s+meaning|means"
    r"|significa(?:r[aá])?|quiere\s+decir)"
)
_DEFINITION_PATTERNS = [
    re.compile(_TERM + _DEFINING_VERB, re.IGNORECASE),
    re.compile(r"se\s+entender[aá]\s+por\s+" + _TERM, re.IGNORECASE),
    re.compile(r"se\s+entiende\s+por\s+" + _TERM, re.IGNORECASE),
]

_STOPWORDS = frozenset(
    [
        "shall",
        "which",
        "where",
        "their",
        "there",
        "these",
        "those",
        "would",
        "under",
        "other",
        "clause",
        "clauses",
        "condition",
        "conditions",
        "paragraph",
        "paragraphs",
        "section",
        "sections",
        "subclause",
        "anexo",
        "anexos",
        "clausula",
        "clausulas",
        "articulo",
        "articulos",
        "conforme",
        "segun",
        "previsto",
        "prevista",
        "previstos",
        "previstas",
        "dispuesto",
        "dispuesta",
        "establecido",
        "establecida",
        "accordance",
        "provided",
        "pursuant",
        "subject",
        "herein",
        "hereof",
        "thereof",
        "contrato",
        "agreement",
        "party",
        "parties",
        "partes",
        "cuando",
        "entre",
        "sobre",
    ]
)


class DefinitionSite(BaseModel):
    clause_no: str
    sentence: str


class DefinedTerm(BaseModel):
    term: str
    language: str
    sites: list[DefinitionSite]  # first is the one usages link to; more than one is a duplicate

    @property
    def clause_no(self) -> str:
        return self.sites[0].clause_no

    @property
    def sentence(self) -> str:
        return self.sites[0].sentence

    @property
    def duplicated(self) -> bool:
        return len(self.sites) > 1


class RawRef(BaseModel):
    from_clause_no: str
    raw: str  # as written, e.g. "cláusula 10.1(k)"
    to_clause_no: str  # normalized like `clauses.clause_no`
    sentence: str  # the sentence that holds the reference; basis of the consistency check


class ResolvedRef(BaseModel):
    from_clause_no: str
    to_clause_no: str  # as cited (normalized); kept even when broken
    resolved_no: str | None  # the clause actually linked, None when broken
    kind: str  # "cross_ref" | "definition"
    broken: bool = False
    mismatch: bool = False
    suggested_target: str | None = None
    check_note: str | None = None
    sentence: str = ""


def _strip_accents(value: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", value) if not unicodedata.combining(c))


def _keywords(text: str) -> set[str]:
    words = (_strip_accents(w).lower() for w in _WORD.findall(unicodedata.normalize("NFC", text)))
    return {w for w in words if w not in _STOPWORDS}


def _sentence_around(text: str, start: int) -> str:
    begin = 0
    end = len(text)
    for match in _SENTENCE_BREAK.finditer(text):
        if match.end() <= start:
            begin = match.end()
        elif match.start() >= start:
            end = match.start()
            break
    return text[begin:end].strip()


def build_definitions(clauses: Sequence[ClauseDraft]) -> dict[str, DefinedTerm]:
    """Dictionary of quoted terms that a clause defines, keyed by the case-folded term.

    A term defined twice keeps both sites, in document order, so nothing is overwritten
    silently; `duplicate_definition_warnings` lists them.
    """
    found: dict[str, DefinedTerm] = {}
    for clause in clauses:
        seen_here: set[str] = set()
        for pattern in _DEFINITION_PATTERNS:
            for match in pattern.finditer(clause.text):
                term = match.group(1).strip()
                key = term.casefold()
                if not term or key in seen_here:
                    continue
                seen_here.add(key)
                sentence = _sentence_around(clause.text, match.start())
                if len(sentence) > _DEFINITION_SENTENCE_MAX:
                    sentence = sentence[: _DEFINITION_SENTENCE_MAX - 1].rstrip() + "…"
                site = DefinitionSite(clause_no=clause.clause_no, sentence=sentence)
                if key in found:
                    found[key].sites.append(site)
                else:
                    found[key] = DefinedTerm(term=term, language=clause.language, sites=[site])
    return found


def duplicate_definition_warnings(definitions: dict[str, DefinedTerm]) -> list[str]:
    warnings = []
    for defined in definitions.values():
        if defined.duplicated:
            where = ", ".join(site.clause_no for site in defined.sites)
            warnings.append(f"term {defined.term!r} is defined more than once: {where}")
    return warnings


def _cited_numbers(pattern_index: int, match: re.Match[str]) -> list[str]:
    keyword = _SINGULAR.get(_strip_accents(match.group("kw")).lower(), match.group("kw"))
    nums = match.group("nums")
    finder = _ROMAN_FINDER if pattern_index == 2 else _NUM_FINDER
    if pattern_index == 1:
        finder = re.compile(r"\d+")
    return [normalize_clause_no(f"{keyword} {n}") for n in finder.findall(nums)]


def find_references(clause: ClauseDraft) -> list[RawRef]:
    """References in a clause body, numbers normalized like `clauses.clause_no`.

    The clause's own heading number is blanked first so it is not read as a citation, and
    a citation of the clause by itself is dropped.
    """
    text = clause.text
    if clause.display_no and text.startswith(clause.display_no):
        text = " " * len(clause.display_no) + text[len(clause.display_no) :]

    hits: list[tuple[int, str, str]] = []  # (start, raw, normalized)
    # Paragraph numbers restart in every special condition: cite them as "SC4.18", and
    # keep the generic rules from also reading the same words as "Condition 4"/"Paragraph 18".
    paragraphs = find_paragraph_refs(text, special_condition_of(clause.clause_no))
    taken = [(start, end) for start, end, _, _ in paragraphs]
    hits.extend((start, raw, number) for start, _, raw, number in paragraphs)

    def free(match: re.Match[str]) -> bool:
        return not any(match.start() < end and start < match.end() for start, end in taken)

    for index, pattern in enumerate(_REF_PATTERNS):
        for match in pattern.finditer(text):
            if free(match):
                for number in _cited_numbers(index, match):
                    hits.append((match.start(), match.group(0), number))
    for match in _SC_PATTERN.finditer(text):
        if free(match):
            hits.append((match.start(), match.group(0), normalize_clause_no(match.group(0))))

    refs: list[RawRef] = []
    seen: set[tuple[str, str]] = set()
    for start, raw, target in sorted(hits):
        if target == clause.clause_no:
            continue
        sentence = _sentence_around(text, start)
        if (target, sentence) in seen:
            continue
        seen.add((target, sentence))
        refs.append(
            RawRef(from_clause_no=clause.clause_no, raw=raw, to_clause_no=target, sentence=sentence)
        )
    return refs


_TRAILING_SUBITEM = re.compile(r"\([a-z]\)$")


def _resolve_target(cited: str, known: set[str]) -> tuple[str | None, bool]:
    """Exact clause, else the enclosing clause: "10.1(k)" inside a clause "10.1" that was
    not split further, because sub-items are only headings when the document formats them so.

    Returns (resolved clause, resolved_to_enclosing). Once the document splits a parent into
    sub-items, a missing sub-item is a broken reference, not a reason to fall back.
    """
    candidate = cited
    while True:
        if candidate in known:
            return candidate, candidate != cited
        shorter = _TRAILING_SUBITEM.sub("", candidate)
        if shorter == candidate:
            return None, False
        if shorter in known and any(k.startswith(shorter + "(") for k in known):
            return None, False
        candidate = shorter


def _definition_usage_pattern(term: str) -> re.Pattern[str]:
    return re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w)")


def link_references(clauses: Sequence[ClauseDraft]) -> list[ResolvedRef]:
    """Cross references and defined-term usages, linked within one document version."""
    known = {c.clause_no for c in clauses}
    resolved: list[ResolvedRef] = []
    for clause in clauses:
        for raw in find_references(clause):
            target, enclosing = _resolve_target(raw.to_clause_no, known)
            resolved.append(
                ResolvedRef(
                    from_clause_no=clause.clause_no,
                    to_clause_no=raw.to_clause_no,
                    resolved_no=target,
                    kind="cross_ref",
                    broken=target is None,
                    sentence=raw.sentence,
                    check_note="resolved_to_enclosing" if enclosing else None,
                )
            )

    definitions = build_definitions(clauses)
    patterns = {key: _definition_usage_pattern(d.term) for key, d in definitions.items()}
    for clause in clauses:
        linked: set[str] = set()
        for key, defined in definitions.items():
            if clause.clause_no in {s.clause_no for s in defined.sites}:
                continue
            if defined.clause_no in linked or not patterns[key].search(clause.text):
                continue
            linked.add(defined.clause_no)
            resolved.append(
                ResolvedRef(
                    from_clause_no=clause.clause_no,
                    to_clause_no=defined.clause_no,
                    resolved_no=defined.clause_no,
                    kind="definition",
                    check_note="duplicate_definition" if defined.duplicated else None,
                )
            )
    return resolved


def _article_root(key: str) -> str:
    return re.split(r"[.(:]", key, maxsplit=1)[0]


def _evidence_keywords(clauses: Sequence[ClauseDraft]) -> dict[str, set[str]]:
    """Keywords of each clause body. A title-only clause (D-31) takes its direct children's
    bodies too: its own text is just a heading, so overlap with it would always be empty (I-44).
    """
    keys = {c.clause_no for c in clauses}
    by_parent: dict[str, list[ClauseDraft]] = {}
    for clause in clauses:
        parent = parent_key(clause.clause_no, keys)
        if parent is not None:
            by_parent.setdefault(parent, []).append(clause)
    result: dict[str, set[str]] = {}
    for clause in clauses:
        words = _keywords(clause.text)
        if is_heading_only(clause.heading, clause.text):
            for child in by_parent.get(clause.clause_no, []):
                words |= _keywords(child.text)
        result[clause.clause_no] = words
    return result


def _alternative_scopes(target: str, keys: set[str]) -> list[list[str]]:
    """Where a better target may be, narrowest first (D-33, I-44): siblings under the same
    parent as the cited clause ("10.1(k)" -> "10.1(*)"), then the other sub-items of the same
    article. Definition keys ("1.1:term") and clauses of other articles are never candidates:
    a whole-document search is drawn to long clauses and common words.
    """
    parent = parent_key(target, keys)
    siblings = (
        sorted(k for k in keys if k != target and parent_key(k, keys) == parent)
        if parent is not None
        else []
    )
    root = _article_root(target)
    same_article = sorted(
        k for k in keys if k != target and k not in siblings and _article_root(k) == root
    )
    scopes = [siblings, same_article]
    return [[k for k in scope if ":" not in k] for scope in scopes]


def _overlap_score(own: set[str], body: set[str]) -> float:
    """Shared keywords divided by the square root of the body's keyword count, so a long
    clause does not win just by containing more words (D-33, I-44).
    """
    if not body:
        return 0.0
    return len(own & body) / math.sqrt(len(body))


def check_reference_consistency(
    refs: Sequence[ResolvedRef], clauses: Sequence[ClauseDraft]
) -> list[ResolvedRef]:
    """Flag references that cite a different clause than their peers for the same subject.

    A reference R (in clause F, citing target T) is marked `mismatch` only when all hold:
    1. A peer reference from another clause has a sentence sharing at least two keywords
       with R's sentence (same subject) and cites a different clause A.
    2. A lies in T's siblings, or else in the same article as T (`_alternative_scopes`); the
       narrowest scope that holds a qualifying A is used.
    3. R's sentence overlaps A's body more than T's body, with overlap normalized by body
       length (`_overlap_score`); a title-only clause counts its children's bodies.
    4. At least as many peers cite A as cite T (R's side is not the majority).
    Otherwise nothing is flagged: without evidence the code does not guess (03 §4.2).
    `suggested_target` is A, `check_note` records the counts.
    """
    body_keywords = _evidence_keywords(clauses)
    keys = {c.clause_no for c in clauses}
    eligible = [r.kind == "cross_ref" and not r.broken and r.resolved_no is not None for r in refs]
    sentence_keywords = [_keywords(r.sentence) for r in refs]

    checked: list[ResolvedRef] = []
    for index, ref in enumerate(refs):
        if not eligible[index] or ref.resolved_no is None:
            checked.append(ref)
            continue
        own_keywords = sentence_keywords[index]
        peers: dict[str, int] = {}  # cited clause -> number of same-subject peer references
        for p_index, peer in enumerate(refs):
            if not eligible[p_index] or peer.resolved_no is None:
                continue
            if peer.from_clause_no == ref.from_clause_no:
                continue
            if len(own_keywords & sentence_keywords[p_index]) >= _MIN_SHARED_KEYWORDS:
                peers[peer.resolved_no] = peers.get(peer.resolved_no, 0) + 1

        own_score = _overlap_score(own_keywords, body_keywords.get(ref.resolved_no, set()))
        best: tuple[int, float, str] | None = None  # (peer count, score, clause_no)
        for scope in _alternative_scopes(ref.resolved_no, keys):
            for alt in scope:
                count = peers.get(alt, 0)
                if alt == ref.from_clause_no:
                    continue
                score = _overlap_score(own_keywords, body_keywords.get(alt, set()))
                # R itself counts for its own target.
                if score <= own_score or count < peers.get(ref.resolved_no, 0) + 1:
                    continue
                # Peer evidence outranks overlap: even length-normalized, overlap still leans
                # toward long bodies (a long clause won with 1.48 over a 2-peer clause with
                # 1.17). Ties keep the earlier candidate: narrower scope, then sorted order.
                if best is None or (count, score) > best[:2]:
                    best = (count, score, alt)
            if best is not None:
                break
        if best is None:
            checked.append(ref)
            continue
        count, score, alt = best
        note = (
            f"cites_other_clause_than_peers; content_overlap {own_score:.2f} vs {score:.2f}; "
            f"peers_for_suggested {count}"
        )
        if ref.check_note:
            note = f"{ref.check_note}; {note}"
        checked.append(
            ref.model_copy(update={"mismatch": True, "suggested_target": alt, "check_note": note})
        )
    return checked


async def store_refs(
    session: AsyncSession, document_version_id: uuid.UUID, refs: Sequence[ResolvedRef]
) -> list[ClauseRef]:
    """Replace the references of one version (idempotent). The caller commits."""
    clause_ids = {
        row[0]: row[1]
        for row in (
            await session.execute(
                select(Clause.clause_no, Clause.id).where(
                    Clause.document_version_id == document_version_id
                )
            )
        ).all()
    }
    await session.execute(
        delete(ClauseRef).where(ClauseRef.from_clause_id.in_(clause_ids.values()))
    )
    rows: list[ClauseRef] = []
    for ref in refs:
        if ref.from_clause_no not in clause_ids:
            raise ValueError(f"reference from unknown clause {ref.from_clause_no!r}")
        to_id = clause_ids.get(ref.resolved_no) if ref.resolved_no else None
        rows.append(
            ClauseRef(
                from_clause_id=clause_ids[ref.from_clause_no],
                to_clause_no=ref.to_clause_no,
                to_clause_id=to_id,
                kind=ref.kind,
                broken=ref.broken,
                mismatch=ref.mismatch,
                suggested_target=ref.suggested_target,
                check_note=ref.check_note,
            )
        )
    session.add_all(rows)
    await session.flush()
    return rows
