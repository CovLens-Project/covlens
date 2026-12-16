"""Ties are broken by document order, so two indexings of one corpus rank the same (B-04)."""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.search.chunks import ClauseText, store_clause_chunks
from covlens.search.embedder import FakeEmbedder
from covlens.search.hybrid import ClauseFilter, SearchMode, hybrid_search

EMBEDDER = FakeEmbedder()
BODY = "MOCK The Offtaker shall pay the capacity charge when availability is low."
# (document title, clause_no, page_from): identical bodies, so every score ties.
CORPUS = [
    ("MOCK_A", "2", 2),
    ("MOCK_A", "1", 2),
    ("MOCK_A", "3", 1),
    ("MOCK_A", "4", None),
    ("MOCK_B", "1", 1),
    ("MOCK_B", "2", 1),
]
EXPECTED = [
    ("MOCK_A", "3"),  # page 1
    ("MOCK_A", "1"),  # page 2, clause 1 before 2
    ("MOCK_A", "2"),
    ("MOCK_A", "4"),  # no page: last in its document
    ("MOCK_B", "1"),
    ("MOCK_B", "2"),
]


async def _index(
    sessions: async_sessionmaker[AsyncSession], code: str, order: list[int]
) -> uuid.UUID:
    async with sessions() as s:
        project = (
            await s.execute(
                text(
                    "INSERT INTO projects (code, name, language, config_key) "
                    "VALUES (:c, 'MOCK p', 'en', 'k') RETURNING id"
                ),
                {"c": code},
            )
        ).scalar_one()
        versions: dict[str, uuid.UUID] = {}
        for title in ("MOCK_A", "MOCK_B"):
            doc = (
                await s.execute(
                    text(
                        "INSERT INTO documents (project_id, role, title) "
                        "VALUES (:p, 'contract', :t) RETURNING id"
                    ),
                    {"p": project, "t": title},
                )
            ).scalar_one()
            versions[title] = (
                await s.execute(
                    text(
                        "INSERT INTO document_versions (document_id, version_label, language, "
                        "is_mock, redistributable, s3_key, sha256, size, mime) VALUES (:d, 'v1', "
                        "'en', true, false, 'k', :h, 1, 'application/pdf') RETURNING id"
                    ),
                    {"d": doc, "h": uuid.uuid4().hex},
                )
            ).scalar_one()
        texts = []
        for i in order:
            title, no, page = CORPUS[i]
            cid = (
                await s.execute(
                    text(
                        "INSERT INTO clauses (id, document_version_id, clause_no, text, text_hash, "
                        "language, page_from, needs_source_check) "
                        "VALUES (:id, :v, :n, :t, 'h', 'en', :p, false) RETURNING id"
                    ),
                    {"id": uuid.uuid4(), "v": versions[title], "n": no, "t": BODY, "p": page},
                )
            ).scalar_one()
            texts.append(ClauseText(clause_id=cid, text=BODY))
        await store_clause_chunks(s, EMBEDDER, texts)
        await s.commit()
    return project  # type: ignore[no-any-return]


async def _order(
    sessions: async_sessionmaker[AsyncSession], project: uuid.UUID, mode: SearchMode
) -> list[tuple[str, str]]:
    async with sessions() as s:
        hits = await hybrid_search(
            s, EMBEDDER, "capacity charge availability", ClauseFilter(project_id=project),
            k=20, mode=mode,
        )  # fmt: skip
        titles = {
            r[0]: r[1]
            for r in (
                await s.execute(
                    text(
                        "SELECT v.id, d.title FROM document_versions v "
                        "JOIN documents d ON d.id = v.document_id WHERE d.project_id = :p"
                    ),
                    {"p": project},
                )
            ).all()
        }
    return [(titles[h.document_version_id], h.clause_no) for h in hits]


@pytest.mark.parametrize("mode", ["hybrid", "keyword", "vector"])
async def test_ties_follow_document_order_whatever_the_ids_and_insert_order(
    sessions: async_sessionmaker[AsyncSession], mode: SearchMode
) -> None:
    forward = await _index(sessions, f"TIE_F_{mode}", [0, 1, 2, 3, 4, 5])
    backward = await _index(sessions, f"TIE_B_{mode}", [5, 4, 3, 2, 1, 0])
    a = await _order(sessions, forward, mode)
    b = await _order(sessions, backward, mode)
    assert a == b == EXPECTED
