"""D-36 (1): source terms reach the vector input only, and only for Korean queries."""

import uuid
from collections.abc import Sequence

import pytest
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.search.chunks import ClauseText, store_clause_chunks
from covlens.search.embedder import FakeEmbedder
from covlens.search.hybrid import ClauseFilter, hybrid_search
from search.seed import Corpus, seed_corpus

TERM = "Fecha de Operación Comercial"
KO_QUERY = "상업운전개시일은 언제인가"


class RecordingEmbedder(FakeEmbedder):
    def __init__(self) -> None:
        super().__init__()
        self.seen: list[list[str]] = []

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.seen.append(list(texts))
        return super().embed(texts)


@pytest.fixture
async def corpus(sessions: async_sessionmaker[AsyncSession]) -> Corpus:
    return await seed_corpus(sessions, FakeEmbedder())


def flt(c: Corpus, versions: list[uuid.UUID], **kw: object) -> ClauseFilter:
    return ClauseFilter.model_validate({"project_id": c.vl, "document_version_ids": versions, **kw})


async def run(
    sessions: async_sessionmaker[AsyncSession],
    query: str,
    f: ClauseFilter,
    mode: str = "hybrid",
) -> RecordingEmbedder:
    emb = RecordingEmbedder()
    async with sessions() as s:
        await hybrid_search(s, emb, query, f, mode=mode)  # type: ignore[arg-type]
    return emb


async def test_spanish_scope_adds_source_term_to_vector_input(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus
) -> None:
    emb = await run(sessions, KO_QUERY, flt(corpus, [corpus.es]))
    assert emb.seen == [[f"{KO_QUERY}\n{TERM}"]]


async def test_language_filter_picks_entries(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus
) -> None:
    emb = await run(sessions, KO_QUERY, flt(corpus, corpus.vl_versions, languages=["en"]))
    assert emb.seen[0][0].endswith("COD; Commercial Operation Date")
    assert TERM not in emb.seen[0][0]


async def test_mixed_language_scope_merges_entries(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus
) -> None:
    emb = await run(sessions, KO_QUERY, flt(corpus, [corpus.v1, corpus.es]))
    sent = emb.seen[0][0]
    assert TERM in sent and "COD" in sent


async def test_project_entries_follow_the_project(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus
) -> None:
    # "인가 사업자" is a vl entry (en); the at project must not get it.
    query = "인가 사업자의 의무"
    vl = await run(sessions, query, flt(corpus, [corpus.v1]))
    at = await run(
        sessions,
        query,
        ClauseFilter(project_id=corpus.at, document_version_ids=[corpus.at_v]),
    )
    assert "Licensee" in vl.seen[0][0]
    assert at.seen[0][0] == query


async def test_vector_mode_expands_and_keyword_mode_does_not_embed(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus
) -> None:
    f = flt(corpus, [corpus.es])
    assert (await run(sessions, KO_QUERY, f, "vector")).seen == [[f"{KO_QUERY}\n{TERM}"]]
    assert (await run(sessions, KO_QUERY, f, "keyword")).seen == []


async def test_english_query_is_unchanged(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus
) -> None:
    emb = await run(sessions, "commercial operation date", flt(corpus, [corpus.es]))
    assert emb.seen == [["commercial operation date"]]


async def test_korean_only_scope_is_not_expanded(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus
) -> None:
    emb = await run(sessions, KO_QUERY, flt(corpus, corpus.vl_versions, languages=["ko"]))
    assert emb.seen == [[KO_QUERY]]


async def test_source_term_stays_out_of_keyword_branch(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus
) -> None:
    # A clause that only the source term could match by words.
    async with sessions() as s:
        cid = (
            await s.execute(
                text(
                    "INSERT INTO clauses (document_version_id, clause_no, text, text_hash, "
                    "language, needs_source_check) VALUES (:v, 'ZZ1', :t, 'h', 'es', false) "
                    "RETURNING id"
                ),
                {"v": corpus.es, "t": f"MOCK {TERM} es la fecha acordada."},
            )
        ).scalar_one()
        await store_clause_chunks(s, FakeEmbedder(), [ClauseText(clause_id=cid, text="x " + TERM)])
        await s.commit()
    emb = RecordingEmbedder()
    async with sessions() as s:
        hits = await hybrid_search(s, emb, KO_QUERY, flt(corpus, [corpus.es]), k=50)
    assert TERM in emb.seen[0][0]
    hit = next(h for h in hits if h.clause_id == cid)  # reached through the vector branch
    assert hit.ranks.keyword is None


@pytest.mark.parametrize(("query", "extra"), [(KO_QUERY, 1), ("commercial operation date", 0)])
async def test_extra_queries_are_fixed(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus, query: str, extra: int
) -> None:
    f = flt(corpus, [corpus.es])

    async def count(q: str) -> int:
        n = 0
        async with sessions() as s:
            engine = (await s.connection()).engine.sync_engine

            def listener(*_: object) -> None:
                nonlocal n
                n += 1

            event.listen(engine, "before_cursor_execute", listener)
            try:
                await hybrid_search(s, FakeEmbedder(), q, f)
            finally:
                event.remove(engine, "before_cursor_execute", listener)
        return n

    base = await count("plain words only")  # no Hangul, no numbers: the baseline
    assert await count(query) - base == extra
