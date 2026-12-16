import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.db.models import ClauseChunk
from covlens.search.chunks import (
    CHILD_EXCERPT_CHARS,
    MAX_CHILDREN_INDEXED,
    ClauseRef,
    ClauseText,
    index_texts,
    store_clause_chunks,
)
from covlens.search.embedder import FakeEmbedder
from search.test_chunks import make_clause


def ref(no: str, text: str, heading: str | None = None) -> ClauseRef:
    return ClauseRef(
        clause_id=uuid.uuid4(), clause_no=no, heading=heading or text.split("\n")[0], text=text
    )


def by_no(clauses: list[ClauseRef]) -> dict[str, str]:
    out = index_texts(clauses)
    return {c.clause_no: out[c.clause_id] for c in clauses}


def test_direct_children_only_and_no_prefix_mixup() -> None:
    got = by_no(
        [
            ref("SC4", "SC4 Curtailment"),
            ref("SC40", "SC40 Other topic"),
            ref("SC4.1", "SC4.1 First paragraph body."),
            ref("SC4.18", "SC4.18 Eighteenth paragraph body."),
            ref("SC4.18(a)", "(a) Deep item should not appear."),
            ref("SC40.1", "SC40.1 Belongs to forty."),
        ]
    )
    assert (
        got["SC4"]
        == "SC4 Curtailment\nSC4.1 First paragraph body.\nSC4.18 Eighteenth paragraph body."
    )
    assert got["SC40"] == "SC40 Other topic\nSC40.1 Belongs to forty."


def test_nested_levels() -> None:
    got = by_no(
        [
            ref("7", "7 Payment"),
            ref("7.1", "7.1 Charges"),
            ref("7.2", "7.2 Invoices are monthly."),
            ref("7.1(a)", "(a) Capacity charge applies."),
            ref("7.1(b)", "(b) Energy charge applies."),
        ]
    )
    assert got["7"] == "7 Payment\n7.1 Charges\n7.2 Invoices are monthly."
    assert got["7.1"] == "7.1 Charges\n(a) Capacity charge applies.\n(b) Energy charge applies."


def test_definition_keys_are_children() -> None:
    got = by_no([ref("1.1", "1.1 Definitions"), ref("1.1:Offtaker", "Offtaker means the buyer.")])
    assert got["1.1"] == "1.1 Definitions\nOfftaker means the buyer."


def test_clause_with_body_is_unchanged() -> None:
    body = "7.1 Charges\nThe Offtaker shall pay monthly."
    got = by_no([ref("7.1", body), ref("7.1(a)", "(a) Child text.")])
    assert got["7.1"] == body


def test_title_only_without_children_is_unchanged() -> None:
    assert by_no([ref("9", "9 Notices")]) == {"9": "9 Notices"}


def test_child_excerpt_is_cut_at_120_chars() -> None:
    got = by_no([ref("SC1", "SC1 Title"), ref("SC1.1", "x" * 300)])
    assert got["SC1"] == "SC1 Title\n" + "x" * CHILD_EXCERPT_CHARS
    assert CHILD_EXCERPT_CHARS == 120


def test_child_limit() -> None:
    clauses = [ref("SC4", "SC4 Title")] + [ref(f"SC4.{i}", f"para {i}") for i in range(1, 98)]
    lines = by_no(clauses)["SC4"].split("\n")
    assert len(lines) == 1 + MAX_CHILDREN_INDEXED
    assert lines[1] == "para 1"


def test_number_only_first_line_is_skipped() -> None:
    got = by_no(
        [
            ref("7", "7 Payment"),
            ref("7.1", "7.1\nThe Offtaker pays."),
            ref("7.2", "(b)\n7.2\nInvoices monthly."),
        ]
    )
    assert got["7"] == "7 Payment\nThe Offtaker pays.\nInvoices monthly."


async def test_store_uses_index_text_and_tsv(sessions: async_sessionmaker[AsyncSession]) -> None:
    cid = await make_clause(sessions, "SC9 Title")
    clauses = [
        ClauseRef(clause_id=cid, clause_no="SC9", heading="SC9 Title", text="SC9 Title"),
        ClauseRef(
            clause_id=uuid.uuid4(),
            clause_no="SC9.1",
            heading="x",
            text="Curtailment pays compensation.",
        ),
    ]
    text = index_texts(clauses)[cid]
    async with sessions() as s:
        await store_clause_chunks(s, FakeEmbedder(), [ClauseText(clause_id=cid, text=text)])
        await s.commit()
        rows = (
            (await s.execute(select(ClauseChunk.text).where(ClauseChunk.clause_id == cid)))
            .scalars()
            .all()
        )
    assert rows == ["SC9 Title\nCurtailment pays compensation."]
