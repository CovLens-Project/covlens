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


class ClauseText(BaseModel):
    model_config = ConfigDict(frozen=True)

    clause_id: uuid.UUID
    text: str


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
