import uuid

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.db.models import ClauseChunk
from covlens.search.chunks import ClauseText, split_text, store_clause_chunks
from covlens.search.embedder import Embedder, FakeEmbedder, content_budget, count_tokens

LONG = " ".join(
    f"Sentence {i} says the Offtaker shall pay the capacity charge monthly." for i in range(120)
)


def test_short_text_is_one_chunk() -> None:
    assert split_text("The Offtaker shall pay.", FakeEmbedder()) == ["The Offtaker shall pay."]


def test_long_text_splits_within_budget_and_keeps_content() -> None:
    e = FakeEmbedder()
    chunks = split_text(LONG, e)
    assert len(chunks) > 1
    assert all(count_tokens(e, c) <= content_budget(e) <= e.max_tokens for c in chunks)
    assert "".join(chunks) == LONG


def test_prefers_sentence_boundaries() -> None:
    chunks = split_text(LONG, FakeEmbedder())
    assert all(c.rstrip().endswith(".") for c in chunks)


def test_single_huge_sentence_splits_on_token_boundary() -> None:
    e = FakeEmbedder()
    text_ = " ".join(f"w{i}" for i in range(1500))
    chunks = split_text(text_, e)
    assert len(chunks) == 3
    assert all(count_tokens(e, c) <= content_budget(e) for c in chunks)
    assert "".join(chunks) == text_


async def make_clause(sessions: async_sessionmaker[AsyncSession], body: str) -> uuid.UUID:
    """Insert project > document > version > clause with raw SQL; returns clause id."""
    async with sessions() as s:
        pid = (
            await s.execute(
                text(
                    "INSERT INTO projects (code, name, language, config_key) "
                    "VALUES ('VL', 'MOCK p', 'en', 'k') "
                    "ON CONFLICT (code) DO UPDATE SET name = projects.name RETURNING id"
                ),
            )
        ).scalar_one()
        did = (
            await s.execute(
                text(
                    "INSERT INTO documents (project_id, role, title) "
                    "VALUES (:p, 'contract', 'MOCK_doc') RETURNING id"
                ),
                {"p": pid},
            )
        ).scalar_one()
        vid = (
            await s.execute(
                text(
                    "INSERT INTO document_versions (document_id, version_label, language, "
                    "is_mock, redistributable, s3_key, sha256, size, mime) "
                    "VALUES (:d, 'v1', 'en', true, false, 'k', :h, 1, 'application/pdf') "
                    "RETURNING id"
                ),
                {"d": did, "h": uuid.uuid4().hex},
            )
        ).scalar_one()
        cid = (
            await s.execute(
                text(
                    "INSERT INTO clauses (document_version_id, clause_no, text, text_hash, "
                    "language, needs_source_check) VALUES (:v, '1', :t, 'h', 'en', false) "
                    "RETURNING id"
                ),
                {"v": vid, "t": body},
            )
        ).scalar_one()
        await s.commit()
    return cid  # type: ignore[no-any-return]


async def test_store_rows_seq_dim_and_idempotent(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    e: Embedder = FakeEmbedder()
    cid = await make_clause(sessions, LONG)
    for _ in range(2):
        async with sessions() as s:
            n = await store_clause_chunks(s, e, [ClauseText(clause_id=cid, text=LONG)])
            await s.commit()
    async with sessions() as s:
        rows = (
            (
                await s.execute(
                    select(ClauseChunk)
                    .where(ClauseChunk.clause_id == cid)
                    .order_by(ClauseChunk.seq)
                )
            )
            .scalars()
            .all()
        )
        dims = (
            (
                await s.execute(
                    text(
                        "SELECT DISTINCT vector_dims(embedding) FROM clause_chunks "
                        "WHERE clause_id=:c"
                    ),
                    {"c": cid},
                )
            )
            .scalars()
            .all()
        )
    assert len(rows) == n > 1
    assert [r.seq for r in rows] == list(range(n))
    assert dims == [1024]
    assert "".join(r.text for r in rows) == LONG


async def test_restore_replaces_changed_text(sessions: async_sessionmaker[AsyncSession]) -> None:
    e = FakeEmbedder()
    cid = await make_clause(sessions, "old")
    async with sessions() as s:
        await store_clause_chunks(s, e, [ClauseText(clause_id=cid, text="old text here")])
        await s.commit()
    async with sessions() as s:
        await store_clause_chunks(s, e, [ClauseText(clause_id=cid, text="new text")])
        await s.commit()
        texts = (
            (await s.execute(select(ClauseChunk.text).where(ClauseChunk.clause_id == cid)))
            .scalars()
            .all()
        )
    assert texts == ["new text"]


async def test_full_text_and_vector_search(sessions: async_sessionmaker[AsyncSession]) -> None:
    e = FakeEmbedder()
    bodies = {
        "capacity": "The Offtaker shall pay the capacity charge monthly.",
        "force": "Force majeure suspends obligations of the affected party.",
        "term": "The term of this agreement is twenty years.",
    }
    ids = {k: await make_clause(sessions, v) for k, v in bodies.items()}
    async with sessions() as s:
        await store_clause_chunks(
            s, e, [ClauseText(clause_id=ids[k], text=v) for k, v in bodies.items()]
        )
        await s.commit()
    mine = [ids[k] for k in bodies]
    async with sessions() as s:
        hit = (
            (
                await s.execute(
                    select(ClauseChunk.clause_id).where(
                        ClauseChunk.clause_id.in_(mine),
                        ClauseChunk.tsv.op("@@")(
                            func.plainto_tsquery(text("'simple'::regconfig"), "majeure")
                        ),
                    )
                )
            )
            .scalars()
            .all()
        )
        assert hit == [ids["force"]]
        query_vec = e.embed([bodies["term"]])[0]
        nearest = (
            await s.execute(
                select(ClauseChunk.clause_id)
                .where(ClauseChunk.clause_id.in_(mine))
                .order_by(ClauseChunk.embedding.op("<=>")(query_vec))
                .limit(1)
            )
        ).scalar_one()
    assert nearest == ids["term"]


def test_over_budget_chunk_raises_instead_of_truncating() -> None:
    class TruncatedCountEmbedder(FakeEmbedder):
        # Mimics the old bug: a tokenizer that stops counting at max_tokens.
        def token_spans(self, text: str) -> list[tuple[int, int]]:
            return super().token_spans(text)[: self.max_tokens]

    text = " ".join(f"w{i}" for i in range(1500))
    with pytest.raises(ValueError, match="over the budget"):
        split_text(text, TruncatedCountEmbedder())
