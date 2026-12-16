"""Hybrid clause search: vector + full text + exact clause number, merged by RRF (02 §6, B-05).

Three branches each give a ranked list of clauses:
  vector   pgvector cosine distance, exact scan (no approximate index at this size)
  keyword  query tokens OR-ed in `to_tsquery('simple')`, ranked by `ts_rank_cd` (D-33)
  exact    clause number written in the query (normalized like B-02) equals `clauses.clause_no`,
           and numbers in the query ("1.400", "97%") that appear in the clause body
The branches are merged with reciprocal rank fusion. `mode` picks one family of branches so
that 10_EVALUATION can compare semantic-only, keyword-only and RRF.
"""

import datetime as dt
import logging
import re
import uuid
from collections.abc import Mapping, Sequence
from typing import Any, Literal

import anyio.to_thread
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Integer, Select, cast, func, or_, select
from sqlalchemy.dialects.postgresql import REGCONFIG
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models import Clause, ClauseChunk, Document, DocumentVersion, Project
from covlens.domain.types import DocumentRole
from covlens.ingest.clauses import clause_evidence_id, find_paragraph_refs, normalize_clause_no
from covlens.llm.glossary import GlossaryEntry, load_glossary
from covlens.search.embedder import Embedder
from covlens.search.expand import expand_for_vector, has_hangul

logger = logging.getLogger("covlens.search.hybrid")

# 60 is the constant of the original RRF paper (Cormack et al. 2009); it keeps one branch's
# top rank from drowning out agreement between the others, and needs no tuning per corpus.
RRF_K = 60
# Chunks (or clauses) taken from each branch before merging. Far above any `k` a node asks for.
BRANCH_LIMIT = 50
EXCERPT_MAX_CHARS = 300  # evidence is an excerpt, never the whole clause text (CLAUDE.md)

# D-33: `plainto_tsquery` ANDs every word, so a sentence-like query matched nothing in the
# 2nd evaluation round. Tokens are OR-ed instead; ts_rank_cd then puts clauses that share
# more of them on top. 3+ chars drops stop-word-like noise ("of", "de", "a"); the cap keeps a
# pasted paragraph from building a huge tsquery.
KEYWORD_MIN_TOKEN_CHARS = 3
KEYWORD_MAX_TOKENS = 32
# 3rd evaluation round (advisor experiment): words such as "del" or "contrato" sit in most
# clauses of the scope, so nearly every clause got a keyword rank and beat a vector-only
# first place in RRF. Dropping tokens found in more than 20% of the scope's chunks moved
# RET-31 from out of the list to 3rd and helped 3 of 4 other queries. With fewer than
# KEYWORD_MIN_SCOPE_CHUNKS chunks the share means little, so nothing is dropped there.
KEYWORD_MAX_DOC_FRACTION = 0.2
KEYWORD_MIN_SCOPE_CHUNKS = 10
# Letters and digits only (Unicode), so no tsquery operator or quote can get through.
_WORD = re.compile(r"[^\W_]+")

# Hangul counts as a word character for `\b` and `[^\W_]`, so "SC4에서" or "COD를" read as one
# word. A space between a Latin/digit run and Hangul puts the particle on its own.
_HANGUL = "\u1100-\u11ff\u3130-\u318f\uac00-\ud7af"
_LATIN_DIGIT = "0-9A-Za-z\u00c0-\u024f"
_LATIN_THEN_HANGUL = re.compile(f"([{_LATIN_DIGIT}])([{_HANGUL}])")
_HANGUL_THEN_LATIN = re.compile(f"([{_HANGUL}])([{_LATIN_DIGIT}])")

SearchMode = Literal["hybrid", "vector", "keyword"]

_CLAUSE_NO_TAIL = r"\d+(?:\.\d+)*(?:\([A-Za-z0-9]{1,4}\))*"
_CLAUSE_NO_PATTERNS = (
    # "SC4.18(a)": a paragraph of a special condition; "Special Condition 4" is "SC4"
    re.compile(r"\bSC\s?\d+[A-Za-z]?\.\d+(?:\([A-Za-z0-9]{1,4}\))*", re.IGNORECASE),
    re.compile(r"\bSpecial\s+Conditions?\s+\d+[A-Za-z]?\b", re.IGNORECASE),
    re.compile(r"\bSC\s?\d+\b", re.IGNORECASE),
    # keyword + number; the space is optional because PDFs give "cláusula10.1(k)"
    re.compile(
        rf"\b(?:clause|cl[aá]usula|condition|paragraph|art[ií]culo)\s*{_CLAUSE_NO_TAIL}",
        re.IGNORECASE,
    ),
    re.compile(r"\bAnexo\s+[IVXLC]+\b", re.IGNORECASE),
    # bare multi-level number: "7.1(d)", "10.1"
    re.compile(r"(?<![\w.,])\d+(?:\.\d+)+(?:\([A-Za-z0-9]{1,4}\))*"),
)
_BARE_WITH_SUFFIX = re.compile(r"(?<![\w.,])\d+(?:\.\d+)*(?:\([A-Za-z0-9]{1,4}\))+")
_NUMBER = re.compile(r"(?<![\w.,])\d+(?:[.,]\d+)*%?")


class ClauseFilter(BaseModel):
    """What the search may look at. Everything but `project_id` narrows further."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    project_id: uuid.UUID
    document_version_ids: list[uuid.UUID] | None = None
    # Versions valid on this date: valid_from <= d < valid_to, NULL meaning open-ended.
    reference_date: dt.date | None = None
    languages: list[str] | None = None
    document_roles: list[DocumentRole] | None = None


class SearchBranchRanks(BaseModel):
    model_config = ConfigDict(frozen=True)

    vector: int | None = None
    keyword: int | None = None
    exact_clause_no: int | None = None
    number: int | None = None


class ClauseHit(BaseModel):
    model_config = ConfigDict(frozen=True)

    clause_id: uuid.UUID
    evidence_id: str
    document_version_id: uuid.UUID
    clause_no: str
    score: float  # RRF sum; ordering also puts exact clause-number matches first
    ranks: SearchBranchRanks
    excerpt: str = Field(max_length=EXCERPT_MAX_CHARS)


def split_hangul_boundaries(query: str) -> str:
    """Put a space between Latin/digit characters and Hangul; "." "(" ")" "%" stay as they are."""
    return _HANGUL_THEN_LATIN.sub(r"\1 \2", _LATIN_THEN_HANGUL.sub(r"\1 \2", query))


def extract_clause_numbers(query: str) -> list[str]:
    """Normalized clause numbers written in the query, in order, without repeats."""
    query = split_hangul_boundaries(query)
    # "SC4 paragraph 18" is one key, SC4.18. Longer matches win over the pieces inside them.
    spans: list[tuple[int, int]] = []
    found: list[tuple[int, str]] = []
    for start, end, _, key in find_paragraph_refs(query):
        spans.append((start, end))
        found.append((start, key))
    for pattern in _CLAUSE_NO_PATTERNS:
        for m in pattern.finditer(query):
            if any(m.start() < e and s < m.end() for s, e in spans):
                continue
            found.append((m.start(), normalize_clause_no(m.group(0))))
            spans.append(m.span())
    out: list[str] = []
    for _, no in sorted(found):
        if no not in out:
            out.append(no)
    return out


def extract_numbers(query: str) -> list[str]:
    """Numbers to look for in clause bodies; clause numbers themselves are left out."""
    rest = split_hangul_boundaries(query)
    # A bare "1.400" is both a possible clause number and a number; only unambiguous clause
    # references (keyword, SC, Anexo, or a "(x)" suffix) are removed here.
    for pattern in (*_CLAUSE_NO_PATTERNS[:-1], _BARE_WITH_SUFFIX):  # all but the bare number
        rest = pattern.sub(" ", rest)
    out: list[str] = []
    for m in _NUMBER.finditer(rest):
        if m.group(0) not in out:
            out.append(m.group(0))
    return out


def keyword_tokens(query: str) -> list[str]:
    """Lower-cased, de-duplicated query words for the OR-ed full-text branch (D-33)."""
    out: list[str] = []
    for word in _WORD.findall(split_hangul_boundaries(query).lower()):
        if len(word) >= KEYWORD_MIN_TOKEN_CHARS and word not in out:
            out.append(word)
            if len(out) == KEYWORD_MAX_TOKENS:
                break
    return out


def rrf_merge(rankings: Mapping[str, Sequence[uuid.UUID]]) -> dict[uuid.UUID, float]:
    """Sum of 1/(RRF_K + rank) over the branches, ranks starting at 1."""
    scores: dict[uuid.UUID, float] = {}
    for ranked in rankings.values():
        for rank, key in enumerate(ranked, start=1):
            scores[key] = scores.get(key, 0.0) + 1.0 / (RRF_K + rank)
    return scores


def _restrict(stmt: Select[Any], f: ClauseFilter) -> Select[Any]:
    stmt = stmt.where(Document.project_id == f.project_id)
    if f.document_version_ids is not None:
        stmt = stmt.where(DocumentVersion.id.in_(f.document_version_ids))
    if f.reference_date is not None:
        stmt = stmt.where(
            or_(
                DocumentVersion.valid_from.is_(None), DocumentVersion.valid_from <= f.reference_date
            ),
            or_(DocumentVersion.valid_to.is_(None), DocumentVersion.valid_to > f.reference_date),
        )
    if f.languages is not None:
        stmt = stmt.where(DocumentVersion.language.in_(f.languages))
    if f.document_roles is not None:
        stmt = stmt.where(Document.role.in_([r.value for r in f.document_roles]))
    return stmt


def _clause_scope(f: ClauseFilter) -> Select[tuple[uuid.UUID]]:
    stmt = (
        select(Clause.id)
        .select_from(Clause)
        .join(DocumentVersion, DocumentVersion.id == Clause.document_version_id)
        .join(Document, Document.id == DocumentVersion.document_id)
    )
    return _restrict(stmt, f)


def _doc_order() -> list[Any]:
    """Tie-break keys that depend on the document, not on ids minted at index time.

    Ids are fresh UUIDs on every index run, so ordering ties by them made the same corpus rank
    differently in two databases (3rd evaluation round). Ids stay only as the last key.
    """
    return [
        Document.title,
        Document.role,
        DocumentVersion.version_label,
        DocumentVersion.valid_from.asc().nulls_last(),
        Clause.page_from.asc().nulls_last(),
        Clause.clause_no,
    ]


def _first_seen(ids: Sequence[uuid.UUID]) -> list[uuid.UUID]:
    """Clause ranking from chunk ranking: a clause keeps the rank of its best chunk."""
    return list(dict.fromkeys(ids))


async def _vector_branch(
    session: AsyncSession, vector: list[float], f: ClauseFilter
) -> list[uuid.UUID]:
    distance = ClauseChunk.embedding.cosine_distance(vector)
    stmt = (
        _clause_scope(f)
        .join(ClauseChunk, ClauseChunk.clause_id == Clause.id)
        .order_by(distance, *_doc_order(), ClauseChunk.seq, Clause.id)
        .limit(BRANCH_LIMIT)
    )
    return _first_seen(list(await session.scalars(stmt)))


async def _selective_tokens(session: AsyncSession, tokens: list[str], f: ClauseFilter) -> list[str]:
    """Tokens that are not in more than KEYWORD_MAX_DOC_FRACTION of the scope's chunks.

    One aggregate query counts every token, so the query count does not grow with them.
    """
    if not tokens:
        return []
    columns = [
        func.count()
        .filter(ClauseChunk.tsv.op("@@")(func.to_tsquery(cast("simple", REGCONFIG), t)))
        .label(f"t{i}")
        for i, t in enumerate(tokens)
    ]
    scope = _clause_scope(f).subquery()
    stmt = (
        select(func.count().label("total"), *columns)
        .select_from(ClauseChunk)
        .join(scope, scope.c.id == ClauseChunk.clause_id)
    )
    row = (await session.execute(stmt)).one()
    total = row.total
    if total < KEYWORD_MIN_SCOPE_CHUNKS:
        return tokens
    return [
        t for i, t in enumerate(tokens) if getattr(row, f"t{i}") <= KEYWORD_MAX_DOC_FRACTION * total
    ]


async def _keyword_branch(session: AsyncSession, query: str, f: ClauseFilter) -> list[uuid.UUID]:
    tokens = await _selective_tokens(session, keyword_tokens(query), f)
    if not tokens:
        return []
    tsq = func.to_tsquery(cast("simple", REGCONFIG), " | ".join(tokens))
    rank = func.ts_rank_cd(ClauseChunk.tsv, tsq)
    stmt = (
        _clause_scope(f)
        .join(ClauseChunk, ClauseChunk.clause_id == Clause.id)
        .where(ClauseChunk.tsv.op("@@")(tsq))
        .order_by(rank.desc(), *_doc_order(), ClauseChunk.seq, Clause.id)
        .limit(BRANCH_LIMIT)
    )
    return _first_seen(list(await session.scalars(stmt)))


async def _clause_no_branch(
    session: AsyncSession, numbers: list[str], f: ClauseFilter
) -> list[uuid.UUID]:
    if not numbers:
        return []
    order = [Clause.clause_no == n for n in numbers]  # earlier in the query ranks first
    stmt = (
        _clause_scope(f)
        .where(Clause.clause_no.in_(numbers))
        .order_by(*[o.desc() for o in order], *_doc_order(), Clause.id)
        .limit(BRANCH_LIMIT)
    )
    return list(await session.scalars(stmt))


def _number_boundary_pattern(number: str) -> str:
    # Neighbours may not be digits, dots or commas; "1.400." at a sentence end still needs
    # to match, so a dot or comma followed by a non-digit is fine.
    return rf"(?<![0-9.,]){re.escape(number)}(?![0-9]|[.,][0-9])"


async def _number_branch(
    session: AsyncSession, numbers: list[str], f: ClauseFilter
) -> list[uuid.UUID]:
    if not numbers:
        return []
    # Match only where the number is not part of a longer one: "21" is not in "2021" or
    # "4.21" but is in "21 días" and "(21)". Sequential scan, as `strpos` was (no index used).
    hits = [Clause.text.op("~")(_number_boundary_pattern(n)) for n in numbers]
    count = sum((cast(h, Integer) for h in hits[1:]), start=cast(hits[0], Integer))
    stmt = (
        _clause_scope(f)
        .where(or_(*hits))
        .order_by(count.desc(), *_doc_order(), Clause.id)
        .limit(BRANCH_LIMIT)
    )
    return list(await session.scalars(stmt))


async def _glossary_entries(
    session: AsyncSession, query: str, f: ClauseFilter
) -> list[GlossaryEntry]:
    """Glossary entries for the project and the languages the search may look at (D-36).

    At most one extra query, and none when the query has no Hangul. Korean documents need no
    source term, so a Korean-only scope gives nothing.
    """
    if not has_hangul(query):
        return []
    if f.languages is not None:
        languages = set(f.languages)
        if languages <= {"ko"}:
            return []
        code = await session.scalar(select(Project.code).where(Project.id == f.project_id))
        codes = [code] if code is not None else []
    else:
        stmt = (
            select(Project.code)
            .add_columns(DocumentVersion.language)
            .select_from(DocumentVersion)
            .join(Document, Document.id == DocumentVersion.document_id)
            .join(Project, Project.id == Document.project_id)
            .distinct()
        )
        rows = (await session.execute(_restrict(stmt, f))).all()
        codes = sorted({r[0] for r in rows})
        languages = {r[1] for r in rows}
    glossary = load_glossary()
    entries: list[GlossaryEntry] = []
    for code in codes:
        for lang in sorted(languages - {"ko"}):
            for entry in glossary.entries_for(code.lower(), lang):
                if entry not in entries:
                    entries.append(entry)
    return entries


async def hybrid_search(
    session: AsyncSession,
    embedder: Embedder,
    query: str,
    filters: ClauseFilter,
    *,
    k: int = 8,
    mode: SearchMode = "hybrid",
) -> list[ClauseHit]:
    """Top `k` clauses. Clauses whose number is written in the query come first (07 B-05).

    `vector` mode is the semantic-only baseline: no keyword, no exact match, no reordering.
    `keyword` mode is full text plus exact matches, merged by RRF without the vector.
    """
    rankings: dict[str, list[uuid.UUID]] = {}
    clause_numbers = extract_clause_numbers(query) if mode != "vector" else []
    if mode in ("hybrid", "vector"):
        # CPU-bound (ONNX); keep it off the event loop (backend/CLAUDE.md).
        # D-36: only the vector input gets source terms; keyword, number and clause-number
        # branches read the query as written.
        entries = await _glossary_entries(session, query, filters)
        vector_input = expand_for_vector(query, entries)
        vectors = await anyio.to_thread.run_sync(embedder.embed, [vector_input])
        rankings["vector"] = await _vector_branch(session, vectors[0], filters)
    if mode in ("hybrid", "keyword"):
        rankings["keyword"] = await _keyword_branch(session, query, filters)
        rankings["exact_clause_no"] = await _clause_no_branch(session, clause_numbers, filters)
        rankings["number"] = await _number_branch(session, extract_numbers(query), filters)

    scores = rrf_merge(rankings)
    exact = set(rankings.get("exact_clause_no", []))
    # Exact clause-number matches are a tier above the fused score: a reader who typed
    # "7.1(d)" wants that clause, whatever the embedding thinks (07 B-05 criterion).
    rows = (
        await session.execute(
            select(
                Clause.id,
                Clause.document_version_id,
                Clause.clause_no,
                func.left(Clause.text, EXCERPT_MAX_CHARS),
                Document.title,
                Document.role,
                DocumentVersion.version_label,
                DocumentVersion.valid_from,
                Clause.page_from,
            )
            .join(DocumentVersion, DocumentVersion.id == Clause.document_version_id)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(Clause.id.in_(list(scores)))
        )
    ).all()
    by_id = {r[0]: r for r in rows}

    def tie_key(cid: uuid.UUID) -> tuple[Any, ...]:
        _, _, clause_no, _, title, role, label, valid_from, page = by_id[cid]
        # Same keys as `_doc_order`, NULLs last; ids only as the final key.
        return (
            title, role, label, valid_from is None, valid_from or dt.date.min,
            page is None, page or 0, clause_no, str(cid),
        )  # fmt: skip

    ordered = sorted(scores, key=lambda cid: (cid not in exact, -scores[cid], *tie_key(cid)))[:k]
    if not ordered:
        return []

    ranks = {
        cid: SearchBranchRanks(
            vector=_rank_of(rankings.get("vector"), cid),
            keyword=_rank_of(rankings.get("keyword"), cid),
            exact_clause_no=_rank_of(rankings.get("exact_clause_no"), cid),
            number=_rank_of(rankings.get("number"), cid),
        )
        for cid in ordered
    }
    hits = [
        ClauseHit(
            clause_id=cid,
            evidence_id=clause_evidence_id(by_id[cid][1], by_id[cid][2]),
            document_version_id=by_id[cid][1],
            clause_no=by_id[cid][2],
            score=scores[cid],
            ranks=ranks[cid],
            excerpt=by_id[cid][3],
        )
        for cid in ordered
    ]
    logger.info("search mode=%s k=%d hits=%d", mode, k, len(hits))
    return hits


def _rank_of(ranked: Sequence[uuid.UUID] | None, cid: uuid.UUID) -> int | None:
    if ranked is None or cid not in ranked:
        return None
    return list(ranked).index(cid) + 1
