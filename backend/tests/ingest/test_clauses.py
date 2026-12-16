"""B-02 clause splitting, hashing, version diff and storage. All fixtures are built here."""

import io
import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import docx
import pymupdf
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from covlens.db.models.documents import Clause
from covlens.db.session import make_sync_engine
from covlens.domain.config import load_project
from covlens.ingest.clauses import (
    ClauseDraft,
    clause_evidence_id,
    compare_versions,
    hash_clause_text,
    normalize_clause_no,
    split_clauses,
    store_clauses,
)
from covlens.ingest.text import DOCX_MIME, PDF_MIME, extract_text

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_TEST_URL = "postgresql+psycopg://covlens:covlens@localhost:5432/covlens_test"

EN = load_project("vl").clause_patterns
ES = load_project("at").clause_patterns

# One entry per line: (kind, text). h = bold larger heading, b = body, t = contents entry.
Page = list[tuple[str, str]]


def build_pdf(pages: list[Page], header: str | None = "MOCK Running Header") -> bytes:
    doc = pymupdf.open()
    for number, items in enumerate(pages, start=1):
        page = doc.new_page(width=595, height=842)
        if header is not None:
            page.insert_text((72, 30), header, fontsize=8, fontname="helv")
        page.insert_text((290, 815), f"Page {number}", fontsize=8, fontname="helv")
        y = 90.0
        for kind, line in items:
            if kind == "h":
                page.insert_text((60, y), line, fontsize=13, fontname="hebo")
                y += 22
            else:
                page.insert_text((90, y), line, fontsize=10, fontname="helv")
                y += 14
        if not items:
            page.draw_rect(pymupdf.Rect(100, 100, 300, 300), fill=(0.5, 0.5, 0.5))
    data: bytes = doc.tobytes()
    doc.close()
    return data


def split_pdf(
    pages: list[Page], patterns: list, language: str, **kw: str | None
) -> list[ClauseDraft]:  # type: ignore[type-arg]
    return split_clauses(extract_text(build_pdf(pages, **kw), PDF_MIME), patterns, language)


EN_PAGES: list[Page] = [
    [
        ("h", "MOCK Agreement Contents"),
        ("t", "SC4 Availability ........ 3"),
        ("t", "Clause 7.1(d) Delay ........ 4"),
        ("h", "SC4 Availability"),
        ("b", "The mock operator keeps availability above the mock floor."),
        ("b", "This follows as set out in Clause 10.1(k) of the mock terms."),
        ("b", "Clause 7.1(d) is applied when the mock date slips."),
    ],
    [
        ("h", "Clause 7.1(d) Delay"),
        ("b", "A mock delay gives the mock lender a right."),
        ("h", "Condition 3 Notices"),
        ("b", "Mock notices are sent in writing."),
    ],
]

ES_PAGES: list[Page] = [
    [
        ("h", "Cláusula 7 Plazo"),
        ("b", "El plazo simulado se cuenta en días."),
        ("b", "Véase la cláusula 10.1(k) para la penalidad simulada."),
        ("h", "cláusula10.1(k) Penalidad"),
        ("b", "La penalidad simulada se aplica por día."),
    ],
    [
        ("h", "Artículo 5 Pagos"),
        ("b", "Los pagos simulados se hacen al mes."),
        ("h", "Anexo III Tarifas"),
        ("b", "Tarifas simuladas del anexo."),
    ],
]


# --- splitting ---------------------------------------------------------------------------


def test_english_patterns_split_clauses_and_skip_references_and_contents() -> None:
    drafts = split_pdf(EN_PAGES, EN, "en")
    assert [d.clause_no for d in drafts] == ["SC4", "7.1(d)", "Condition 3"]
    sc4 = drafts[0]
    # Reference inside the body and the "Clause 7.1(d) is applied" body line stay in SC4's text.
    assert "as set out in Clause 10.1(k)" in sc4.text
    assert "Clause 7.1(d) is applied" in sc4.text
    assert sc4.heading == "SC4 Availability"
    assert (sc4.page_from, sc4.page_to) == (1, 1)
    assert (drafts[1].page_from, drafts[2].page_to) == (2, 2)
    assert sc4.bbox is not None and sc4.bbox[0] < sc4.bbox[2]
    assert not any(d.needs_source_check for d in drafts)


def test_contents_entries_and_cover_lines_are_not_clauses() -> None:
    pages: list[Page] = [
        [
            ("h", "MOCK Agreement"),
            ("t", "Clause 7 Definitions ........ 12"),
            ("t", "Clause 8 .... 14"),
        ],
        [("h", "Clause 7 Definitions"), ("b", "Mock definitions follow.")],
    ]
    drafts = split_pdf(pages, EN, "en")
    assert [d.clause_no for d in drafts] == ["7"]
    assert drafts[0].page_from == 2


def test_spanish_patterns_including_unspaced_notation() -> None:
    drafts = split_pdf(ES_PAGES, ES, "es")
    assert [d.clause_no for d in drafts] == ["7", "10.1(k)", "Articulo 5", "Anexo III"]
    unspaced = drafts[1]
    assert unspaced.display_no == "cláusula10.1(k)"
    assert "Véase la cláusula 10.1(k)" in drafts[0].text  # reference stays in body
    assert all(d.language == "es" for d in drafts)


@pytest.mark.parametrize(
    ("matched", "expected"),
    [
        ("Clause 7.1(d)", "7.1(d)"),
        ("Clause 7.1(D)", "7.1(d)"),
        ("cláusula10.1(k)", "10.1(k)"),
        ("Cláusula 10.1(k)", "10.1(k)"),
        ("7.1(d)", "7.1(d)"),
        ("SC 4", "SC4"),
        ("sc4a", "SC4A"),
        ("Condition 3", "Condition 3"),
        ("paragraphs 18", "Paragraph 18"),
        ("Artículo 5", "Articulo 5"),
        ("anexo iii", "Anexo III"),
    ],
)
def test_clause_number_normalization(matched: str, expected: str) -> None:
    assert normalize_clause_no(matched) == expected


def test_indent_cue_marks_heading_without_bold_or_size() -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((60, 100), "Clause 7 Plain outdented heading", fontsize=10, fontname="helv")
    for i, line in enumerate(
        ["Body line one of the mock text.", "Body line two of the mock text."]
    ):
        page.insert_text((100, 120 + 14 * i), line, fontsize=10, fontname="helv")
    page.insert_text(
        (100, 160),
        "Clause 9 mentioned at line start of wrapped body.",
        fontsize=10,
        fontname="helv",
    )
    data: bytes = doc.tobytes()
    drafts = split_clauses(extract_text(data, PDF_MIME), EN, "en")
    assert [d.clause_no for d in drafts] == ["7"]


def test_page_numbers_and_running_headers_are_not_in_clause_text() -> None:
    drafts = split_pdf(EN_PAGES, EN, "en")
    for d in drafts:
        assert "Running Header" not in d.text
        assert "Page 1" not in d.text and "Page 2" not in d.text


def test_docx_splits_on_paragraph_start_and_ignores_header_footer() -> None:
    document = docx.Document()
    document.sections[0].header.paragraphs[0].text = "Clause 99 MOCK header text"
    document.sections[0].footer.paragraphs[0].text = "MOCK footer 1"
    document.add_paragraph("MOCK_agreement cover paragraph")
    document.add_paragraph("Clause 7.1(d) Delay")
    document.add_paragraph("A mock delay applies, see Clause 10.1(k) for more.")
    document.add_paragraph("SC4 Availability")
    document.add_paragraph("Mock availability text that is long enough.")
    buffer = io.BytesIO()
    document.save(buffer)
    drafts = split_clauses(extract_text(buffer.getvalue(), DOCX_MIME), EN, "en")
    assert [d.clause_no for d in drafts] == ["7.1(d)", "SC4"]
    assert drafts[0].page_from is None and drafts[0].page_to is None
    assert drafts[0].bbox is None
    assert "Clause 10.1(k)" in drafts[0].text
    assert all("header" not in d.text and "footer" not in d.text for d in drafts)


def test_clause_on_pages_without_text_layer_needs_source_check() -> None:
    pages: list[Page] = [
        [("h", "Clause 1 Scope"), ("b", "Mock scope text for the first mock clause.")],
        [],  # scanned page: only a drawn shape
        [("h", "Clause 2 Term"), ("b", "Mock term text for the second mock clause.")],
        [],
    ]
    # No running header: a header alone would give the scanned page enough characters (B-01).
    drafts = split_pdf(pages, EN, "en", header=None)
    first, second = drafts
    assert (first.page_from, first.page_to, first.needs_source_check) == (1, 2, True)
    assert (second.page_from, second.page_to, second.needs_source_check) == (3, 4, True)


def test_clause_without_blank_pages_is_not_flagged() -> None:
    drafts = split_pdf(EN_PAGES, EN, "en")
    assert [d.needs_source_check for d in drafts] == [False, False, False]


def test_duplicate_clause_number_gets_a_suffix() -> None:
    pages: list[Page] = [
        [
            ("h", "Clause 1 Scope"),
            ("b", "Mock text a."),
            ("h", "Clause 1 Scope again"),
            ("b", "Mock text b."),
        ]
    ]
    assert [d.clause_no for d in split_pdf(pages, EN, "en")] == ["1", "1~2"]


# --- hashing and version diff ------------------------------------------------------------


def test_hash_ignores_line_breaks_spacing_and_unicode_form() -> None:
    a = "The mock operator   keeps\navailability  above the floor. "
    b = "The mock operator keeps availability above the floor."
    assert hash_clause_text(a) == hash_clause_text(b)
    assert hash_clause_text("café mock") == hash_clause_text("café mock")
    assert hash_clause_text(b) != hash_clause_text(b.replace("above", "below"))


V1: list[Page] = [
    [
        ("h", "SC4 Availability"),
        ("b", "The mock operator keeps availability above the mock floor."),
        ("b", "Deductions follow the mock approval only."),
        ("h", "Clause 2 Definitions"),
        ("b", "Floor Start Date means the mock date of 2025-01-01."),
        ("h", "Clause 3 Old Notices"),
        ("b", "Mock notices go by post."),
    ]
]
V2: list[Page] = [
    [
        ("h", "SC4 Availability"),
        ("b", "The mock operator keeps availability"),
        ("b", "above the mock floor. Deductions follow"),
        ("b", "the   mock approval only."),
        ("h", "Clause 2 Definitions"),
        ("b", "Floor Start Date means the mock date of 2025-06-01."),
        ("h", "Clause 4 New Reports"),
        ("b", "Mock reports are monthly."),
    ]
]


def test_case1_sc4_unchanged_definitions_modified_with_added_and_removed() -> None:
    old = split_pdf(V1, EN, "en")
    new = split_pdf(V2, EN, "en")
    diff = compare_versions(old, new)
    assert [c.clause_no for c in diff.unchanged] == ["SC4"]
    assert old[0].text_hash == new[0].text_hash
    assert [c.new.clause_no for c in diff.modified] == ["2"]
    assert diff.modified[0].old.text_hash != diff.modified[0].new.text_hash
    assert [c.clause_no for c in diff.added] == ["4"]
    assert [c.clause_no for c in diff.removed] == ["3"]


# --- storage -----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    url = os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_URL)
    eng = make_sync_engine(url)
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
        conn.execute(text("DELETE FROM projects"))
        project = conn.execute(
            text("INSERT INTO projects (code, name, language, config_key) "
                 "VALUES ('VL','p','en','vl') RETURNING id")
        ).scalar_one()  # fmt: skip
        doc = conn.execute(
            text("INSERT INTO documents (project_id, role, title) "
                 "VALUES (:p,'contract','MOCK_contract.pdf') RETURNING id"),
            {"p": project},
        ).scalar_one()  # fmt: skip
        return conn.execute(  # type: ignore[no-any-return]
            text("INSERT INTO document_versions (document_id, version_label, language, is_mock, "
                 "redistributable, s3_key, sha256, size, mime) VALUES (:d,'v1','en',true,false,"
                 "'k','h',1,'x') RETURNING id"),
            {"d": doc},
        ).scalar_one()  # fmt: skip


async def test_store_clauses_is_idempotent_and_evidence_id_has_04_format(
    version_id: uuid.UUID,
) -> None:
    url = os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_URL)
    async_engine = create_async_engine(url, poolclass=NullPool)
    factory = async_sessionmaker(async_engine, expire_on_commit=False)
    drafts = split_pdf(V1, EN, "en")
    try:
        async with factory() as session:
            first = await store_clauses(session, version_id, drafts)
            await session.commit()
        async with factory() as session:
            second = await store_clauses(session, version_id, drafts)
            await session.commit()
        async with factory() as session:
            rows = (
                await session.scalars(
                    select(Clause).where(Clause.document_version_id == version_id)
                )
            ).all()
    finally:
        await async_engine.dispose()

    assert len(first) == len(second) == len(rows) == 3
    assert {r.clause_no for r in rows} == {"SC4", "2", "3"}
    sc4 = next(r for r in rows if r.clause_no == "SC4")
    assert sc4.text_hash == drafts[0].text_hash and sc4.page_from == 1
    assert clause_evidence_id(version_id, sc4.clause_no) == f"clause:{version_id}:SC4"
