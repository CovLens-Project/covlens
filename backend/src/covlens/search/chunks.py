"""Split clause text into chunks of at most `max_tokens` and store them (03 §4.2)."""

import itertools
import logging
import re
import uuid
from collections.abc import Sequence

import anyio.to_thread
from pydantic import BaseModel, ConfigDict
from sqlalchemy import cast, delete, func, insert
from sqlalchemy.dialects.postgresql import REGCONFIG
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models import ClauseChunk
from covlens.search.embedder import Embedder, content_budget, count_tokens

logger = logging.getLogger("covlens.search.chunks")

EMBED_BATCH = 16
_BOUNDARY = re.compile(r"(?<=[.!?。！？])\s+|\n+")


# D-31: a clause whose text beyond its heading has at most this many non-space characters is a
# title-only parent. Its one-line text loses semantic queries to the paragraphs below it.
HEADING_ONLY_MAX_EXTRA_CHARS = 0
# D-31: first-line excerpt length per child, and the number of children excerpted (VL SC4 has 97).
CHILD_EXCERPT_CHARS = 120
MAX_CHILDREN_INDEXED = 40
_KEY_BOUNDARY = ".(:"
# A first line that is only a number ("7.1(a)", "(a)", "SC4", "12.") carries no meaning.
_NUMBER_ONLY = re.compile(
    r"(?:\([A-Za-z0-9]+\)|[A-Za-z]{0,3}\s?\d+(?:\.\d+)*(?:\([A-Za-z0-9]+\))*[.)]?)"
)


class ClauseText(BaseModel):
    model_config = ConfigDict(frozen=True)

    clause_id: uuid.UUID
    text: str


class ClauseRef(BaseModel):
    """One clause of a version, as needed to build its index text."""

    model_config = ConfigDict(frozen=True)

    clause_id: uuid.UUID
    clause_no: str
    heading: str | None
    text: str


def _is_heading_only(clause: ClauseRef) -> bool:
    heading = (clause.heading or "").strip()
    rest = clause.text.strip().replace(heading, "", 1) if heading else clause.text.strip()
    return len("".join(rest.split())) <= HEADING_ONLY_MAX_EXTRA_CHARS


def _parent_key(key: str, keys: set[str]) -> str | None:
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


def _first_line(clause: ClauseRef) -> str:
    for raw in clause.text.splitlines():
        line = raw.strip()
        if line and line != clause.clause_no and not _NUMBER_ONLY.fullmatch(line):
            return line[:CHILD_EXCERPT_CHARS]
    return ""


def index_texts(clauses: Sequence[ClauseRef]) -> dict[uuid.UUID, str]:
    """Text to embed and full-text index per clause (D-31); `clauses.text` is not changed.

    Title-only parents get the first line of each direct child appended.
    """
    keys = {c.clause_no for c in clauses}
    children: dict[str, list[ClauseRef]] = {}
    for c in clauses:
        parent = _parent_key(c.clause_no, keys)
        if parent is not None:
            children.setdefault(parent, []).append(c)
    result: dict[uuid.UUID, str] = {}
    for c in clauses:
        result[c.clause_id] = c.text
        if not _is_heading_only(c):
            continue
        lines = [_first_line(k) for k in children.get(c.clause_no, [])[:MAX_CHILDREN_INDEXED]]
        lines = [ln for ln in lines if ln]
        if lines:
            result[c.clause_id] = "\n".join([c.text.rstrip(), *lines])
    return result


def _pieces(text: str) -> list[str]:
    """Contiguous slices ending at paragraph or sentence boundaries (whitespace kept)."""
    cuts = [0] + [m.end() for m in _BOUNDARY.finditer(text)] + [len(text)]
    return [text[a:b] for a, b in itertools.pairwise(cuts) if b > a]


def _split_by_tokens(piece: str, embedder: Embedder, budget: int) -> list[str]:
    spans = embedder.token_spans(piece)
    starts = [spans[i][0] for i in range(0, len(spans), budget)]
    starts[0] = 0
    ends = [*starts[1:], len(piece)]
    return [piece[a:b] for a, b in zip(starts, ends, strict=True)]


def split_text(text: str, embedder: Embedder) -> list[str]:
    """Chunks that join back to `text`; each has at most `content_budget` tokens."""
    budget = content_budget(embedder)
    if count_tokens(embedder, text) <= budget:
        return [text]
    return _check_budget(_split_long(text, embedder, budget), embedder, budget)


def _check_budget(chunks: list[str], embedder: Embedder, budget: int) -> list[str]:
    # An over-budget chunk would be truncated silently at embedding time, losing text.
    for chunk in chunks:
        tokens = count_tokens(embedder, chunk)
        if tokens > budget:
            raise ValueError(f"chunk has {tokens} tokens, over the budget of {budget}")
    return chunks


def _split_long(text: str, embedder: Embedder, budget: int) -> list[str]:
    chunks: list[str] = []
    current = ""
    for piece in _pieces(text):
        if current and count_tokens(embedder, current + piece) <= budget:
            current += piece
            continue
        if current:
            chunks.append(current)
            current = ""
        if count_tokens(embedder, piece) <= budget:
            current = piece
        else:
            *full, current = _split_by_tokens(piece, embedder, budget)
            chunks.extend(full)
    if current:
        chunks.append(current)
    return chunks


def _embed_all(embedder: Embedder, texts: Sequence[str]) -> list[list[float]]:
    vectors: list[list[float]] = []
    for i in range(0, len(texts), EMBED_BATCH):
        vectors.extend(embedder.embed(texts[i : i + EMBED_BATCH]))
    return vectors


async def store_clause_chunks(
    session: AsyncSession, embedder: Embedder, clauses: Sequence[ClauseText]
) -> int:
    """Replace the chunks of each clause. Idempotent; the caller commits. Returns chunk count."""
    plan = [
        (c.clause_id, seq, t) for c in clauses for seq, t in enumerate(split_text(c.text, embedder))
    ]
    # CPU-bound (ONNX); keep it off the event loop (backend/CLAUDE.md).
    vectors = await anyio.to_thread.run_sync(_embed_all, embedder, [t for _, _, t in plan])
    await session.execute(
        delete(ClauseChunk).where(ClauseChunk.clause_id.in_([c.clause_id for c in clauses]))
    )
    if plan:
        # Multi-row VALUES (not executemany): tsv is a SQL expression and NOT NULL.
        await session.execute(
            insert(ClauseChunk).values(
                [
                    {
                        "clause_id": cid,
                        "seq": seq,
                        "text": t,
                        "embedding": vec,
                        "tsv": func.to_tsvector(cast("simple", REGCONFIG), t),
                    }
                    for (cid, seq, t), vec in zip(plan, vectors, strict=True)
                ]
            )
        )
    logger.info("stored chunks, clauses=%d chunks=%d", len(clauses), len(plan))
    return len(plan)
