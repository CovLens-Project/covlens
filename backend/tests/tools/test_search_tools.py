import uuid

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.ingest.clauses import clause_evidence_id
from covlens.search.embedder import FakeEmbedder
from covlens.search.hybrid import ClauseFilter
from covlens.tools.search import (
    ClauseNotFoundError,
    InvalidEvidenceIdError,
    SearchClausesArgs,
    get_clause,
    get_clause_by_no,
    search_clauses,
)
from search.seed import CLAUSES_ES, CLAUSES_V1, Corpus, seed_corpus

EMBEDDER = FakeEmbedder()


@pytest.fixture
async def corpus(sessions: async_sessionmaker[AsyncSession]) -> Corpus:
    return await seed_corpus(sessions, EMBEDDER)


async def test_search_clauses_returns_hits(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus
) -> None:
    f = ClauseFilter(project_id=corpus.vl, document_version_ids=[corpus.v1])
    async with sessions() as s:
        hits = await search_clauses(s, EMBEDDER, "clause 10.1(k)", f, k=3)
    assert len(hits) == 3
    assert hits[0].clause_no == "10.1(k)"


@pytest.mark.parametrize("k", [0, 51])
def test_search_args_bounds(k: int) -> None:
    f = ClauseFilter(project_id=uuid.uuid4())
    with pytest.raises(ValidationError):
        SearchClausesArgs(query="x", filters=f, k=k)


def test_search_args_reject_empty_query_and_extras() -> None:
    f = ClauseFilter(project_id=uuid.uuid4())
    with pytest.raises(ValidationError):
        SearchClausesArgs(query="", filters=f)
    with pytest.raises(ValidationError):
        SearchClausesArgs.model_validate({"query": "x", "filters": f, "limit": 3})


async def test_get_clause_by_evidence_id(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus
) -> None:
    async with sessions() as s:
        d = await get_clause(s, clause_evidence_id(corpus.es, "Anexo III"))
    assert d.text == CLAUSES_ES["Anexo III"]
    assert d.document_version_id == corpus.es
    assert d.language == "es"
    assert d.document_role == "license"
    assert d.is_mock is False
    assert d.needs_source_check is False
    assert d.page_from is None and d.bbox is None
    assert d.clause_id == corpus.clause_ids[(corpus.es, "Anexo III")]


async def test_get_clause_by_no(sessions: async_sessionmaker[AsyncSession], corpus: Corpus) -> None:
    async with sessions() as s:
        d = await get_clause_by_no(s, corpus.v1, "7.1(d)")
        by_id = await get_clause(s, d.evidence_id)
    assert d.text == CLAUSES_V1["7.1(d)"]
    assert d.valid_to is not None
    assert by_id == d


async def test_get_clause_missing_raises(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus
) -> None:
    async with sessions() as s:
        with pytest.raises(ClauseNotFoundError):
            await get_clause_by_no(s, corpus.v1, "99.9")
        with pytest.raises(ClauseNotFoundError):
            await get_clause(s, clause_evidence_id(uuid.uuid4(), "7.1(d)"))


@pytest.mark.parametrize(
    "bad",
    ["", "cell:abc:A1", "clause:not-a-uuid:7", f"clause:{uuid.uuid4()}", f"clause:{uuid.uuid4()}:"],
)
async def test_get_clause_invalid_evidence_id(
    sessions: async_sessionmaker[AsyncSession], bad: str
) -> None:
    async with sessions() as s:
        with pytest.raises((InvalidEvidenceIdError, ValidationError)):
            await get_clause(s, bad)
