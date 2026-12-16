import datetime as dt
import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.domain.types import DocumentRole
from covlens.ingest.clauses import clause_evidence_id
from covlens.search.embedder import FakeEmbedder
from covlens.search.hybrid import (
    EXCERPT_MAX_CHARS,
    RRF_K,
    ClauseFilter,
    ClauseHit,
    SearchMode,
    extract_clause_numbers,
    extract_numbers,
    hybrid_search,
    keyword_tokens,
    rrf_merge,
)
from search.seed import CLAUSES_V1, Corpus, seed_corpus

EMBEDDER = FakeEmbedder()


@pytest.fixture
async def corpus(sessions: async_sessionmaker[AsyncSession]) -> Corpus:
    return await seed_corpus(sessions, EMBEDDER)


async def search(
    sessions: async_sessionmaker[AsyncSession],
    query: str,
    f: ClauseFilter,
    *,
    k: int = 50,
    mode: SearchMode = "hybrid",
) -> list[ClauseHit]:
    async with sessions() as s:
        return await hybrid_search(s, EMBEDDER, query, f, k=k, mode=mode)


def flt(c: Corpus, **kw: object) -> ClauseFilter:
    base: dict[str, object] = {"project_id": c.vl, "document_version_ids": c.vl_versions}
    base.update(kw)
    return ClauseFilter.model_validate(base)


def versions(hits: list[ClauseHit]) -> set[uuid.UUID]:
    return {h.document_version_id for h in hits}


def test_extract_clause_numbers() -> None:
    assert extract_clause_numbers("clause 7.1(d)") == ["7.1(d)"]
    assert extract_clause_numbers("see cláusula10.1(k) and SC 4") == ["10.1(k)", "SC4"]
    assert extract_clause_numbers("Anexo iii tarifas") == ["Anexo III"]
    assert extract_clause_numbers("what is in 7.1(d)?") == ["7.1(d)"]
    assert extract_clause_numbers("payment due") == []


def test_extract_numbers_skips_clause_references() -> None:
    assert extract_numbers("clause 7.1(d) says 1.400 and 97%") == ["1.400", "97%"]
    assert extract_numbers("clause 7.1(d)") == []


def test_rrf_merge_is_sum_of_reciprocal_ranks() -> None:
    a, b = uuid.uuid4(), uuid.uuid4()
    scores = rrf_merge({"x": [a, b], "y": [b]})
    assert scores[a] == pytest.approx(1 / (RRF_K + 1))
    assert scores[b] == pytest.approx(1 / (RRF_K + 2) + 1 / (RRF_K + 1))


@pytest.mark.parametrize("mode", ["hybrid", "keyword"])
async def test_exact_clause_no_is_first(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus, mode: SearchMode
) -> None:
    hits = await search(
        sessions, "clause 7.1(d)", flt(corpus, document_version_ids=[corpus.v1, corpus.es]),
        mode=mode,
    )  # fmt: skip
    assert hits[0].clause_no == "7.1(d)"
    assert hits[0].document_version_id == corpus.v1
    assert hits[0].evidence_id == clause_evidence_id(corpus.v1, "7.1(d)")
    assert hits[0].ranks.exact_clause_no == 1


async def test_spanish_clause_no_without_space_is_first(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus
) -> None:
    hits = await search(sessions, "cláusula10.1(k)", flt(corpus, languages=["es"]))
    assert hits[0].clause_no == "10.1(k)"
    assert hits[0].document_version_id == corpus.es
    # every version has a 10.1(k); all of them come before anything else
    all_hits = await search(sessions, "cláusula10.1(k)", flt(corpus))
    leading = [h.clause_no for h in all_hits[:3]]
    assert leading == ["10.1(k)"] * 3


async def test_exact_beats_vector_agreement(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus
) -> None:
    # The query text equals SC4's body, so the vector branch ranks SC4 first; the written
    # clause number must still win.
    query = f"clause 7.1(d) {CLAUSES_V1['SC4']}"
    hits = await search(sessions, query, flt(corpus, document_version_ids=[corpus.v1]))
    assert hits[0].clause_no == "7.1(d)"


async def test_numbers_match_body(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus
) -> None:
    hits = await search(sessions, "charge 1.400", flt(corpus, document_version_ids=[corpus.v1]))
    assert hits[0].clause_no == "7.1(d)"
    assert hits[0].ranks.number == 1
    hits = await search(
        sessions, "97%", flt(corpus, document_version_ids=[corpus.v1]), mode="keyword"
    )
    assert [h.clause_no for h in hits if h.ranks.number] == ["7.1(d)"]


async def test_filter_project(sessions: async_sessionmaker[AsyncSession], corpus: Corpus) -> None:
    f = ClauseFilter(project_id=corpus.at)
    hits = await search(sessions, "payment tariff", f)
    assert corpus.at_v in versions(hits)
    assert not versions(hits) & set(corpus.vl_versions)
    # the other project's version id is not reachable through this project
    f2 = ClauseFilter(project_id=corpus.at, document_version_ids=[corpus.v1])
    assert await search(sessions, "capacity charge", f2) == []


async def test_filter_versions(sessions: async_sessionmaker[AsyncSession], corpus: Corpus) -> None:
    hits = await search(sessions, "capacity charge", flt(corpus, document_version_ids=[corpus.v2]))
    assert hits
    assert versions(hits) == {corpus.v2}


async def test_filter_reference_date(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus
) -> None:
    pair = [corpus.v1, corpus.v2]
    before = await search(
        sessions, "capacity charge", flt(corpus, document_version_ids=pair,
                                         reference_date=dt.date(2024, 12, 31)))  # fmt: skip
    assert versions(before) == {corpus.v1}
    # valid_to is exclusive: on the switch day only the new version is valid
    on_day = await search(
        sessions, "capacity charge", flt(corpus, document_version_ids=pair,
                                         reference_date=dt.date(2025, 1, 1)))  # fmt: skip
    assert versions(on_day) == {corpus.v2}
    # open-ended (NULL) versions are valid on any date
    es = await search(
        sessions, "contrato", flt(corpus, document_version_ids=[corpus.es],
                                  reference_date=dt.date(2030, 1, 1)))  # fmt: skip
    assert versions(es) == {corpus.es}
    too_early = await search(
        sessions, "capacity charge", flt(corpus, document_version_ids=pair,
                                         reference_date=dt.date(2023, 1, 1)))  # fmt: skip
    assert too_early == []


async def test_filter_language_and_role(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus
) -> None:
    es = await search(sessions, "capacidad disponibilidad", flt(corpus, languages=["es"]))
    assert versions(es) == {corpus.es}
    en = await search(sessions, "capacity charge", flt(corpus, languages=["en"]))
    assert corpus.es not in versions(en)
    lic = await search(sessions, "capacity", flt(corpus, document_roles=[DocumentRole.LICENSE]))
    assert versions(lic) == {corpus.es}


async def test_mock_versions_are_searched_like_any_other(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus
) -> None:
    # D-32: the source of a version (is_mock) is a record, not a search filter.
    hits = await search(
        sessions, "mock-flagged capacity charge", ClauseFilter(project_id=corpus.vl)
    )
    assert corpus.mock in versions(hits)
    assert "include_mock" not in ClauseFilter.model_fields


async def test_filter_rejects_unknown_fields(corpus: Corpus) -> None:
    with pytest.raises(ValueError):
        ClauseFilter.model_validate({"project_id": corpus.vl, "bogus": 1})


async def test_modes(sessions: async_sessionmaker[AsyncSession], corpus: Corpus) -> None:
    f = flt(corpus)
    query = "capacity charge availability"
    vec = await search(sessions, query, f, mode="vector")
    kw = await search(sessions, query, f, mode="keyword")
    hy = await search(sessions, query, f, mode="hybrid")
    assert vec and kw and hy
    assert all(h.ranks.vector is not None and h.ranks.keyword is None for h in vec)
    assert all(h.ranks.vector is None for h in kw)
    assert all(h.ranks.keyword is not None or h.ranks.number is not None for h in kw)
    # hybrid is the union of what the two single-branch modes found
    assert {h.clause_id for h in hy} == {h.clause_id for h in vec} | {h.clause_id for h in kw}
    both = [h for h in hy if h.ranks.vector and h.ranks.keyword]
    assert both
    best_single = max(h.score for h in vec + kw)
    assert max(h.score for h in both) > best_single  # agreement raises the fused score


async def test_vector_mode_finds_identical_text(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus
) -> None:
    hits = await search(sessions, CLAUSES_V1["SC4"], flt(corpus), mode="vector")
    assert hits[0].clause_id == corpus.clause_ids[(corpus.v1, "SC4")]
    assert hits[0].ranks.vector == 1


async def test_vector_mode_ignores_clause_numbers(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus
) -> None:
    hits = await search(sessions, "clause 7.1(d)", flt(corpus), mode="vector")
    assert all(h.ranks.exact_clause_no is None for h in hits)


async def test_k_limits_and_excerpt_is_capped(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus
) -> None:
    hits = await search(
        sessions, "clause 12 records audit", flt(corpus, document_version_ids=[corpus.v1]), k=2
    )
    assert len(hits) == 2
    long_hit = next(h for h in hits if h.clause_no == "12")
    assert len(long_hit.excerpt) == EXCERPT_MAX_CHARS
    assert len(corpus.clause_ids) > 0


async def test_one_hit_per_clause(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus
) -> None:
    # clause "12" has several chunks; it must appear once
    hits = await search(sessions, "records audit metered output", flt(corpus))
    ids = [h.clause_id for h in hits]
    assert len(ids) == len(set(ids))


def test_keyword_tokens_rules() -> None:
    assert keyword_tokens("The Charge, the CHARGE of 97%!") == ["the", "charge"]
    assert keyword_tokens("a:* & b | !c ('x') \\") == []
    assert keyword_tokens("cláusula 10.1(k) Año") == ["cláusula", "año"]
    assert len(keyword_tokens(" ".join(f"word{i}" for i in range(100)))) == 32


async def test_keyword_branch_is_or_not_and(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus
) -> None:
    # "zebra" and "quantum" are in no clause: with AND nothing would match
    query = "which clause says the offtaker must pay zebra quantum"
    hits = await search(
        sessions, query, flt(corpus, document_version_ids=[corpus.v1]), mode="keyword"
    )
    assert any(h.ranks.keyword is not None for h in hits)


async def test_keyword_more_shared_words_rank_higher(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus
) -> None:
    hits = await search(
        sessions,
        "capacity charge availability below contract year",
        flt(corpus, document_version_ids=[corpus.v1]),
        mode="keyword",
    )
    keyword_hits = sorted((h for h in hits if h.ranks.keyword), key=lambda h: h.ranks.keyword or 0)
    assert keyword_hits[0].clause_no == "7.1(d)"
    assert keyword_hits[0].ranks.keyword == 1


@pytest.mark.parametrize("mode", ["hybrid", "keyword"])
async def test_special_characters_do_not_break_search(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus, mode: SearchMode
) -> None:
    query = "capacity' & charge | !(availability):* \\ \"quoted\" it's <-> 97%"
    hits = await search(sessions, query, flt(corpus), mode=mode)
    assert any(h.ranks.keyword is not None for h in hits)


async def test_short_tokens_only_skip_keyword_branch(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus
) -> None:
    hits = await search(sessions, "of a to in ?", flt(corpus), mode="keyword")
    assert hits == []
    hybrid = await search(sessions, "of a to in ?", flt(corpus))
    assert all(h.ranks.keyword is None for h in hybrid)


async def test_exact_clause_no_still_first_with_or_keyword(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus
) -> None:
    query = "clause 7.1(d) terminate Seller fails to pay thirty days"
    hits = await search(sessions, query, flt(corpus, document_version_ids=[corpus.v1]))
    assert hits[0].clause_no == "7.1(d)"
    assert any(h.clause_no == "10.1(k)" and h.ranks.keyword for h in hits)


async def test_keyword_respects_filters(
    sessions: async_sessionmaker[AsyncSession], corpus: Corpus
) -> None:
    query = "offtaker payment capacity charge unrelated words"
    f = flt(corpus, document_version_ids=[corpus.v2], languages=["en"],
            reference_date=dt.date(2025, 6, 1))  # fmt: skip
    hits = await search(sessions, query, f, mode="keyword")
    assert hits
    assert versions(hits) == {corpus.v2}


def test_korean_particles_do_not_glue_to_latin_and_digits() -> None:
    assert extract_clause_numbers("Anexo III가 정한 요율") == ["Anexo III"]
    assert extract_clause_numbers("SC4에서 정한 보상") == ["SC4"]
    assert extract_clause_numbers("SC4.18(a)는 무엇인가") == ["SC4.18(a)"]
    assert extract_clause_numbers("7.1(d)의 요율") == ["7.1(d)"]
    assert "cod" in keyword_tokens("COD를 넘기면")
    assert "cod를" not in keyword_tokens("COD를 넘기면")


def test_korean_particles_keep_numbers_whole() -> None:
    assert extract_numbers("가용률 97%에서 1.400을 적용") == ["97%", "1.400"]
    assert extract_numbers("1,400.5원") == ["1,400.5"]


async def _seed_scope(
    sessions: async_sessionmaker[AsyncSession], bodies: dict[str, str], code: str
) -> tuple[uuid.UUID, uuid.UUID, dict[str, uuid.UUID]]:
    from sqlalchemy import text

    from covlens.search.chunks import ClauseText, store_clause_chunks
    from search.seed import _project, _version

    async with sessions() as s:
        project = await _project(s, code)
        version = await _version(
            s, project, role="contract", language="es", valid_from=None, valid_to=None,
            is_mock=True,
        )  # fmt: skip
        ids: dict[str, uuid.UUID] = {}
        texts: list[ClauseText] = []
        for no, body in bodies.items():
            cid = (
                await s.execute(
                    text(
                        "INSERT INTO clauses (document_version_id, clause_no, text, text_hash, "
                        "language, needs_source_check) VALUES (:v, :n, :t, 'h', 'es', false) "
                        "RETURNING id"
                    ),
                    {"v": version, "n": no, "t": body},
                )
            ).scalar_one()
            ids[no] = cid
            texts.append(ClauseText(clause_id=cid, text=body))
        await store_clause_chunks(s, EMBEDDER, texts)
        await s.commit()
    return project, version, ids


def _scope_bodies(n: int) -> dict[str, str]:
    bodies = {f"{i}.1": f"MOCK el contrato dispone la obligacion numero{i}." for i in range(n)}
    bodies["99.1"] = "MOCK el contrato fija la penalidad por retraso de la fecha COD."
    return bodies


async def test_common_token_is_dropped_in_a_large_scope(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    project, version, ids = await _seed_scope(sessions, _scope_bodies(14), "B04-COMMON")
    f = ClauseFilter(project_id=project, document_version_ids=[version])
    # "contrato" is in every chunk: alone it gives the keyword branch nothing
    only_common = await search(sessions, "contrato", f, mode="keyword")
    assert all(h.ranks.keyword is None for h in only_common)
    # a rare token still ranks its clause first
    mixed = await search(sessions, "contrato penalidad", f, mode="keyword")
    assert mixed[0].clause_id == ids["99.1"]
    assert mixed[0].ranks.keyword == 1
    assert sum(h.ranks.keyword is not None for h in mixed) == 1


async def test_common_token_is_kept_in_a_small_scope(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    project, version, _ = await _seed_scope(sessions, _scope_bodies(3), "B04-SMALL")
    f = ClauseFilter(project_id=project, document_version_ids=[version])
    hits = await search(sessions, "contrato", f, mode="keyword")
    assert sum(h.ranks.keyword is not None for h in hits) == 4


async def test_number_matches_only_at_number_boundaries(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    bodies = {
        "A": "MOCK vigente desde 2021 hasta nueva orden.",
        "B": "MOCK see SC4.21 for details.",
        "C": "MOCK plazo de 21 días corridos.",
        "D": "MOCK plazo de (21) días.",
        "E": "MOCK the cap is 1.400 and falls to 97%.",
        "F": "MOCK la cifra es 21,5 y 21.5 por ciento.",
        "G": "MOCK ends in 21.",
    }
    project, version, ids = await _seed_scope(sessions, bodies, "B04-NUM")
    f = ClauseFilter(project_id=project, document_version_ids=[version])
    got = {h.clause_id for h in await search(sessions, "plazo de 21", f, mode="keyword")
           if h.ranks.number is not None}  # fmt: skip
    assert got == {ids["C"], ids["D"], ids["G"]}
    hits = await search(sessions, "tope 1.400 y 97%", f, mode="keyword")
    assert [h.clause_id for h in hits if h.ranks.number is not None] == [ids["E"]]
