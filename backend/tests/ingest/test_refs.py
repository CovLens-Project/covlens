"""B-03 defined terms, cross-reference linking, broken references, consistency.

All clause text is invented and marked MOCK; nothing comes from the dataset.
"""

import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from covlens.db.models.documents import Clause, ClauseChunk, ClauseLabel, ClauseRef
from covlens.db.session import make_sync_engine
from covlens.ingest.clauses import ClauseDraft, hash_clause_text, store_clauses
from covlens.ingest.refs import (
    ResolvedRef,
    build_definitions,
    check_reference_consistency,
    duplicate_definition_warnings,
    find_references,
    link_references,
    store_refs,
)

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_TEST_URL = "postgresql+psycopg://covlens:covlens@localhost:5432/covlens_test"


def draft(display_no: str, clause_no: str, body: str, language: str = "es") -> ClauseDraft:
    text_ = f"{display_no} {body}"
    return ClauseDraft(
        clause_no=clause_no,
        display_no=display_no,
        heading=text_.split("\n")[0],
        text=text_,
        text_hash=hash_clause_text(text_),
        language=language,
        page_from=None,
        page_to=None,
        bbox=None,
        needs_source_check=False,
    )


def case3_mock() -> list[ClauseDraft]:
    """MOCK stand-in for CASE-3: 7.1(d) cites 10.1(k) but the penalty text is in 10.1(l)."""
    return [
        draft(
            "7.1(d)",
            "7.1(d)",
            "MOCK. La penalidad por retraso en la fecha COD se aplica según la cláusula 10.1(k).",
        ),
        draft(
            "cláusula 10.1(k)",
            "10.1(k)",
            "MOCK. La falta de entrega o mantenimiento de la garantía constituye "
            "incumplimiento del contrato.",
        ),
        draft(
            "cláusula 10.1(l)",
            "10.1(l)",
            "MOCK. La penalidad por retraso en la fecha COD se calcula por cada día de retraso.",
        ),
        draft(
            "Anexo III",
            "Anexo III",
            "MOCK. La penalidad por retraso se rige por la cláusula 10.1(l).",
        ),
    ]


def by_pair(refs: list[ResolvedRef]) -> dict[tuple[str, str], ResolvedRef]:
    return {(r.from_clause_no, r.to_clause_no): r for r in refs if r.kind == "cross_ref"}


# --- consistency (CASE-3) -------------------------------------------------------------------


def test_case3_wrong_clause_number_is_flagged_with_suggested_target() -> None:
    clauses = case3_mock()
    refs = check_reference_consistency(link_references(clauses), clauses)
    pairs = by_pair(refs)
    flagged = pairs[("7.1(d)", "10.1(k)")]
    assert flagged.mismatch is True
    assert flagged.suggested_target == "10.1(l)"
    assert flagged.check_note
    assert flagged.broken is False


def test_case3_corroborating_reference_is_not_flagged() -> None:
    clauses = case3_mock()
    refs = check_reference_consistency(link_references(clauses), clauses)
    annex = by_pair(refs)[("Anexo III", "10.1(l)")]
    assert annex.mismatch is False
    assert annex.suggested_target is None


def test_no_peer_evidence_means_no_mismatch() -> None:
    clauses = [c for c in case3_mock() if c.clause_no != "Anexo III"]
    refs = check_reference_consistency(link_references(clauses), clauses)
    assert not any(r.mismatch for r in refs)


def test_agreeing_references_are_not_flagged() -> None:
    clauses = case3_mock()
    clauses[0] = draft(
        "7.1(d)",
        "7.1(d)",
        "MOCK. La penalidad por retraso en la fecha COD sigue la cláusula 10.1(l).",
    )
    refs = check_reference_consistency(link_references(clauses), clauses)
    assert not any(r.mismatch for r in refs)


def test_title_only_target_with_matching_children_is_consistent() -> None:
    # I-44 XREF-03: the cited clause is a bare title; its sub-items hold the content.
    clauses = [
        draft("7.1(f)", "7.1(f)", "MOCK. The security deposit is returned under clause 18."),
        draft("Anexo III", "Anexo III", "MOCK. The security deposit follows clause 19.1(a)."),
        draft("18", "18", ""),
        draft("18.1", "18.1", "MOCK. The security deposit is returned after final acceptance."),
        draft("19.1(a)", "19.1(a)", "MOCK. The security deposit amount is fixed in the annex."),
    ]
    refs = check_reference_consistency(link_references(clauses), clauses)
    ref = by_pair(refs)[("7.1(f)", "18")]
    assert ref.mismatch is False
    assert ref.suggested_target is None


def _without(clauses: list[ClauseDraft], *clause_nos: str) -> list[ClauseDraft]:
    return [c for c in clauses if c.clause_no not in clause_nos]


def _flag_for_7_1_d(
    clauses: list[ClauseDraft], extra: list[ResolvedRef] | None = None
) -> ResolvedRef:
    refs = [*link_references(clauses), *(extra or [])]
    return by_pair(check_reference_consistency(refs, clauses))[("7.1(d)", "10.1(k)")]


def test_short_correct_sibling_beats_long_cited_clause() -> None:
    # Both candidates are cited by a peer. The long clause shares more raw keywords with the
    # sentence (4 vs 2) but only because it has many; length-normalized the short one wins.
    clauses = case3_mock()
    clauses.append(
        draft(
            "cláusula 10.1(d)",
            "10.1(d)",
            "MOCK. La penalidad por retraso en la fecha COD aplica; además el pago, la entrega, "
            "la garantía, el mantenimiento, la operación, el proyecto, el contrato, la energía, "
            "la capacidad, la disponibilidad, el despacho, la medición, la facturación, "
            "la auditoría, el seguro, el financiamiento, la construcción, la interconexión, "
            "la transmisión, la regulación, la propiedad, la jurisdicción y el arbitraje.",
        )
    )
    clauses.append(
        draft(
            "Anexo V", "Anexo V", "MOCK. La penalidad por retraso se rige por la cláusula 10.1(d)."
        )
    )
    flagged = _flag_for_7_1_d(clauses)
    assert flagged.mismatch is True
    assert flagged.suggested_target == "10.1(l)"


def _peer_scenario(
    long_peers: int, short_peers: int, short_body: str | None = None
) -> list[ClauseDraft]:
    """7.1(d) cites 10.1(k); 10.1(d) is long, 10.1(l) is short; peers cite one or the other."""
    clauses = case3_mock()
    clauses = _without(clauses, "Anexo III")
    clauses.append(
        draft(
            "cláusula 10.1(d)",
            "10.1(d)",
            "MOCK. La penalidad por retraso en la fecha COD aplica; además el pago, la entrega.",
        )
    )
    # The short clause shares fewer keywords with the 7.1(d) sentence than the long one.
    short_body = short_body or "MOCK. La penalidad por retraso se calcula por día."
    clauses = [
        draft("cláusula 10.1(l)", "10.1(l)", short_body) if c.clause_no == "10.1(l)" else c
        for c in clauses
    ]
    numerals = iter(["I", "II", "III", "IV", "V", "VI"])
    for target, n in (("10.1(d)", long_peers), ("10.1(l)", short_peers)):
        for _ in range(n):
            numeral = next(numerals)
            clauses.append(
                draft(
                    f"Anexo {numeral}",
                    f"Anexo {numeral}",
                    f"MOCK. La penalidad por retraso se rige por la cláusula {target}.",
                )
            )
    return clauses


def test_suggestion_prefers_clause_with_more_peers_over_higher_overlap() -> None:
    clauses = _peer_scenario(long_peers=1, short_peers=2)
    refs = check_reference_consistency(link_references(clauses), clauses)
    own = _flag_for_7_1_d(clauses)
    assert own.mismatch is True
    assert own.suggested_target == "10.1(l)"
    assert "peers_for_suggested 2" in (own.check_note or "")
    assert any(r.mismatch for r in refs)


def test_equal_peer_counts_fall_back_to_overlap_score() -> None:
    # One peer each: the better overlap wins, long clause first, then the short one once it
    # shares more of the sentence.
    clauses = _peer_scenario(long_peers=1, short_peers=1)
    assert _flag_for_7_1_d(clauses).suggested_target == "10.1(d)"
    tight = "MOCK. La penalidad por retraso en la fecha COD aplica."
    clauses = _peer_scenario(long_peers=1, short_peers=1, short_body=tight)
    assert _flag_for_7_1_d(clauses).suggested_target == "10.1(l)"


def test_equal_peers_and_score_pick_first_clause_in_sorted_order() -> None:
    body = "MOCK. La penalidad por retraso en la fecha COD se calcula por día."
    clauses = [
        draft(
            "7.1(d)",
            "7.1(d)",
            "MOCK. La penalidad por retraso en la fecha COD sigue la cláusula 10.1(k).",
        ),
        draft("10.1(k)", "10.1(k)", "MOCK. La garantía del contrato."),
        draft("10.1(m)", "10.1(m)", body),
        draft("10.1(a)", "10.1(a)", body),
        draft(
            "Anexo I", "Anexo I", "MOCK. La penalidad por retraso se rige por la cláusula 10.1(m)"
        ),
        draft(
            "Anexo II", "Anexo II", "MOCK. La penalidad por retraso se rige por la cláusula 10.1(a)"
        ),
    ]
    assert _flag_for_7_1_d(clauses).suggested_target == "10.1(a)"


def test_flagged_set_is_unchanged_by_the_ranking() -> None:
    # Candidates are admitted by score and peer count alone (not by rank), so the flagged
    # references are the ones the old ordering flagged: the wrong 7.1(d) citation and the
    # single annex that cites 10.1(d) against two peers for 10.1(l).
    clauses = _peer_scenario(long_peers=1, short_peers=2)
    flagged = {
        (r.from_clause_no, r.to_clause_no): r.suggested_target
        for r in check_reference_consistency(link_references(clauses), clauses)
        if r.mismatch
    }
    assert flagged == {("7.1(d)", "10.1(k)"): "10.1(l)", ("Anexo I", "10.1(d)"): "10.1(l)"}


def test_clause_of_another_article_is_not_suggested() -> None:
    # The peer cites 19.1(a), whose body matches the sentence well, but it is another article.
    clauses = _without(case3_mock(), "10.1(l)", "Anexo III")
    clauses.append(
        draft("19.1(a)", "19.1(a)", "MOCK. La penalidad por retraso en la fecha COD aplica.")
    )
    clauses.append(
        draft(
            "Anexo IV",
            "Anexo IV",
            "MOCK. La penalidad por retraso se rige por la cláusula 19.1(a).",
        )
    )
    flagged = _flag_for_7_1_d(clauses)
    assert flagged.mismatch is False
    assert flagged.suggested_target is None


def test_definition_key_is_not_suggested() -> None:
    # A peer reference that resolved to a definition key of the same article is never a target.
    clauses = _without(case3_mock(), "10.1(l)", "Anexo III")
    clauses.append(
        draft(
            "10.1:Penalidad",
            "10.1:Penalidad",
            "MOCK. penalidad por retraso en la fecha COD aplica.",
        )
    )
    clauses.append(draft("Anexo IV", "Anexo IV", "MOCK. Texto sin referencias."))
    peer = ResolvedRef(
        from_clause_no="Anexo IV",
        to_clause_no="10.1:Penalidad",
        resolved_no="10.1:Penalidad",
        kind="cross_ref",
        sentence="MOCK. La penalidad por retraso se rige por la definición.",
    )
    flagged = _flag_for_7_1_d(clauses, [peer])
    assert flagged.mismatch is False
    assert flagged.suggested_target is None


def test_missing_parent_clause_keeps_search_inside_the_article() -> None:
    # "10.1" is absent, so the parent of "10.1(k)" is the article "10"; siblings are its
    # descendants. A better-matching clause of article 11 cited by a peer is still ignored.
    clauses = case3_mock()
    clauses.append(draft("10", "10", ""))
    clauses.append(
        draft("11.1(a)", "11.1(a)", "MOCK. La penalidad por retraso en la fecha COD aplica.")
    )
    clauses.append(
        draft(
            "Anexo IV",
            "Anexo IV",
            "MOCK. La penalidad por retraso se rige por la cláusula 11.1(a).",
        )
    )
    flagged = _flag_for_7_1_d(clauses)
    assert flagged.mismatch is True
    assert flagged.suggested_target == "10.1(l)"


# --- linking ------------------------------------------------------------------------------


def test_missing_target_is_broken() -> None:
    clauses = [
        draft("Clause 1", "1", "MOCK. See Clause 99.9 and clause 2.", "en"),
        draft("Clause 2", "2", "MOCK. Body.", "en"),
    ]
    pairs = by_pair(link_references(clauses))
    assert pairs[("1", "99.9")].broken is True
    assert pairs[("1", "99.9")].resolved_no is None
    assert pairs[("1", "2")].broken is False
    assert pairs[("1", "2")].resolved_no == "2"


def test_sub_item_falls_back_to_enclosing_clause() -> None:
    clauses = [
        draft("Clause 1", "1", "MOCK. Per Clause 2.1(b).", "en"),
        draft("Clause 2.1", "2.1", "MOCK. (a) x (b) y.", "en"),
    ]
    ref = by_pair(link_references(clauses))[("1", "2.1(b)")]
    assert ref.broken is False and ref.resolved_no == "2.1"
    assert ref.check_note == "resolved_to_enclosing"


def test_missing_sub_item_is_broken_when_document_splits_the_parent() -> None:
    clauses = [
        draft("Clause 1", "1", "MOCK. See Clause 10.1(z).", "en"),
        draft("Clause 10.1", "10.1", "MOCK. Parent.", "en"),
        draft("Clause 10.1(a)", "10.1(a)", "MOCK. Item a.", "en"),
    ]
    ref = by_pair(link_references(clauses))[("1", "10.1(z)")]
    assert ref.broken is True and ref.resolved_no is None
    assert ref.check_note is None


def test_reference_forms_are_normalized_like_clause_numbers() -> None:
    clause = draft(
        "Clause 1",
        "1",
        "MOCK. cláusula10.1(k), Clause 7.1(D), Condition 3, SC4, Artículo 5, Anexo III, "
        "paragraph 18.",
    )
    assert [r.to_clause_no for r in find_references(clause)] == [
        "10.1(k)",
        "7.1(d)",
        "Condition 3",
        "SC4",
        "Articulo 5",
        "Anexo III",
        "Paragraph 18",
    ]


def test_percentages_after_keywords_are_not_references() -> None:
    clause = draft(
        "Clause 1",
        "1",
        "MOCK. Availability of at least Condition 80% and Condition 93.4 per cent, "
        "or Clause 95 percent, but Condition 8 and Clause 7.1 apply.",
        "en",
    )
    assert [r.to_clause_no for r in find_references(clause)] == ["Condition 8", "7.1"]


def test_percentage_ends_a_list_without_dropping_earlier_numbers() -> None:
    clause = draft("Clause 1", "1", "MOCK. See Clause 5 and 6%.", "en")
    assert [r.to_clause_no for r in find_references(clause)] == ["5"]


def test_lists_yield_one_reference_per_number() -> None:
    clause = draft(
        "Clause 1",
        "1",
        "MOCK. Under clauses 7.1 and 7.2, or Clause 3.1(a), 3.1(b) and 4.\n"
        "Pay within 10 days per Clause 5, 30 days.",
        "en",
    )
    assert [r.to_clause_no for r in find_references(clause)] == [
        "7.1",
        "7.2",
        "3.1(a)",
        "3.1(b)",
        "4",
        "5",
    ]


def test_own_heading_number_is_not_a_reference() -> None:
    clause = draft("Clause 7.1", "7.1", "MOCK. Applies together with Clause 7.2.", "en")
    assert [r.to_clause_no for r in find_references(clause)] == ["7.2"]
    self_cite = draft("Clause 7.1", "7.1", "MOCK. This Clause 7.1 applies.", "en")
    assert find_references(self_cite) == []


# --- definitions --------------------------------------------------------------------------


def test_definitions_english_and_spanish() -> None:
    clauses = [
        draft(
            "Clause 1",
            "1",
            'MOCK. "Availability" means the share of hours the plant is ready. '
            "“Delay” shall mean a late milestone.",
            "en",
        ),
        draft(
            "cláusula 2",
            "2",
            'MOCK. «Garantía» significa la garantía simulada. Se entenderá por "Retraso" '
            "la demora simulada.",
        ),
    ]
    defs = build_definitions(clauses)
    assert set(defs) == {"availability", "delay", "garantía", "retraso"}
    assert defs["availability"].clause_no == "1" and defs["availability"].language == "en"
    assert (
        defs["availability"].sentence.startswith("MOCK") or "means" in defs["availability"].sentence
    )
    assert defs["garantía"].clause_no == "2" and defs["garantía"].language == "es"
    assert duplicate_definition_warnings(defs) == []


def test_duplicate_definition_keeps_both_and_warns() -> None:
    clauses = [
        draft("Clause 1", "1", 'MOCK. "Plant" means the first mock plant.', "en"),
        draft("Clause 2", "2", 'MOCK. "Plant" means the second mock plant.', "en"),
    ]
    defs = build_definitions(clauses)
    assert [s.clause_no for s in defs["plant"].sites] == ["1", "2"]
    warnings = duplicate_definition_warnings(defs)
    assert len(warnings) == 1 and "'Plant'" in warnings[0]


def test_definition_usage_links_to_defining_clause() -> None:
    clauses = [
        draft("Clause 1", "1", 'MOCK. "Availability" means the ready share.', "en"),
        draft("Clause 2", "2", "MOCK. The Availability must reach the target.", "en"),
        draft("Clause 3", "3", "MOCK. Unrelated availability text in lower case.", "en"),
    ]
    refs = link_references(clauses)
    usage = [r for r in refs if r.kind == "definition"]
    assert [(r.from_clause_no, r.to_clause_no, r.broken) for r in usage] == [("2", "1", False)]


# --- storage ------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    eng = make_sync_engine(os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_URL))
    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    with eng.begin() as conn:
        cfg = Config(str(BACKEND_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")
    yield eng
    eng.dispose()


@pytest.fixture
def version_id(engine: Engine) -> uuid.UUID:
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM clauses"))  # children cascade
        conn.execute(text("DELETE FROM document_versions"))
        conn.execute(text("DELETE FROM documents"))
        conn.execute(text("DELETE FROM projects"))
        project = conn.execute(
            text("INSERT INTO projects (code, name, language, config_key) "
                 "VALUES ('AT','p','es','at') RETURNING id")
        ).scalar_one()  # fmt: skip
        doc = conn.execute(
            text("INSERT INTO documents (project_id, role, title) "
                 "VALUES (:p,'contract','MOCK_contract.pdf') RETURNING id"),
            {"p": project},
        ).scalar_one()  # fmt: skip
        return conn.execute(  # type: ignore[no-any-return]
            text("INSERT INTO document_versions (document_id, version_label, language, is_mock, "
                 "redistributable, s3_key, sha256, size, mime) VALUES (:d,'v1','es',true,false,"
                 "'k','h',1,'x') RETURNING id"),
            {"d": doc},
        ).scalar_one()  # fmt: skip


async def test_store_refs_is_idempotent_and_version_can_be_reprocessed(
    version_id: uuid.UUID,
) -> None:
    clauses = [*case3_mock(), draft("Anexo IV", "Anexo IV", "MOCK. Ver la cláusula 99.")]
    refs = check_reference_consistency(link_references(clauses), clauses)
    async_engine = create_async_engine(
        os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_URL), poolclass=NullPool
    )
    factory = async_sessionmaker(async_engine, expire_on_commit=False)
    try:
        async with factory() as session:
            await store_clauses(session, version_id, clauses)
            await store_refs(session, version_id, refs)
            session.add_all(
                [
                    ClauseLabel(
                        clause_id=(
                            await session.scalar(
                                select(Clause.id).where(Clause.clause_no == "10.1(k)")
                            )
                        ),
                        label="mock_label",
                        source="llm",
                    )
                ]
            )
            await session.commit()
        async with factory() as session:
            await store_refs(session, version_id, refs)  # same refs again
            await session.commit()
        async with factory() as session:
            rows = (await session.execute(select(ClauseRef))).scalars().all()
            assert len(rows) == len(refs)
            by_to = {r.to_clause_no: r for r in rows}
            assert by_to["10.1(k)"].mismatch and by_to["10.1(k)"].suggested_target == "10.1(l)"
            assert by_to["99"].broken and by_to["99"].to_clause_id is None
            assert by_to["10.1(l)"].to_clause_id is not None

        # I-30: re-splitting the version with children present must not hit a FK error.
        async with factory() as session:
            await store_clauses(session, version_id, clauses)
            await session.commit()
        async with factory() as session:
            assert (await session.execute(select(ClauseRef))).scalars().all() == []
            assert (await session.execute(select(ClauseLabel))).scalars().all() == []
            assert (await session.execute(select(ClauseChunk))).scalars().all() == []
            await store_refs(session, version_id, refs)
            await session.commit()
        async with factory() as session:
            assert len((await session.execute(select(ClauseRef))).scalars().all()) == len(refs)
    finally:
        await async_engine.dispose()


def test_deleting_a_target_clause_keeps_the_reference_unlinked(
    engine: Engine, version_id: uuid.UUID
) -> None:
    with engine.begin() as conn:
        a = conn.execute(
            text("INSERT INTO clauses (document_version_id, clause_no, text, text_hash, language) "
                 "VALUES (:v,'1','t','h','en') RETURNING id"), {"v": version_id}
        ).scalar_one()  # fmt: skip
        b = conn.execute(
            text("INSERT INTO clauses (document_version_id, clause_no, text, text_hash, language) "
                 "VALUES (:v,'2','t','h','en') RETURNING id"), {"v": version_id}
        ).scalar_one()  # fmt: skip
        conn.execute(
            text("INSERT INTO clause_refs (from_clause_id, to_clause_no, to_clause_id, kind) "
                 "VALUES (:a,'2',:b,'cross_ref')"), {"a": a, "b": b}
        )  # fmt: skip
        conn.execute(text("DELETE FROM clauses WHERE id = :b"), {"b": b})
        row = conn.execute(text("SELECT to_clause_id FROM clause_refs")).one()
        assert row.to_clause_id is None
        conn.execute(text("DELETE FROM clauses WHERE id = :a"), {"a": a})
        assert conn.execute(text("SELECT count(*) FROM clause_refs")).scalar_one() == 0
