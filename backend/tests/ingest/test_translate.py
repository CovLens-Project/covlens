"""B-09: clause translation in the document stage. Fake LLM, test DB; texts are invented MOCK."""

import json
import os
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm.exc import NoResultFound
from sqlalchemy.pool import NullPool

from covlens.db.models.documents import ClauseTranslation
from covlens.db.session import make_sync_engine
from covlens.ingest.clauses import ClauseDraft, hash_clause_text, store_clauses
from covlens.ingest.translate import (
    TranslationSummary,
    current_prompt_version,
    translate_document_clauses,
)
from covlens.llm import LlmContext
from covlens.llm.backend import LlmRequest, LlmResponse, Usage
from covlens.llm.calllog import InMemoryCallLog
from covlens.llm.fake import FakeBackend
from covlens.llm.glossary import GlossaryEntry
from covlens.llm.translation_check import check_original_term_annotation

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_TEST_URL = "postgresql+psycopg://covlens:covlens@localhost:5432/covlens_test"

EN_TEXT = (
    "MOCK. The Availability shall be at least 93.4% by 30 June 2019, "
    "and the Long-stop Date is 90 days later."
)
ES_TEXT = "MOCK. El plazo de pago es de 45 días y la multa es de 2,5% del contrato."
KO_TEXT = "MOCK. 이 조항은 이미 한국어이다. 30일."

GOOD_EN = (
    "가용률(Availability)은 2019년 6월 30일까지 93.4% 이상이어야 하며 "
    "최종 기한(Long-stop Date)은 90일 후이다."
)
GOOD_ES = "지급 기한은 45일이고 위약금은 계약의 2,5%이다."

Responder = Callable[[int, dict[str, Any]], Any]


CUT = {"__cut__": True}  # a responder returns this to simulate an answer cut at max_tokens


class Scripted(FakeBackend):
    """Fake backend whose answer is computed from the request."""

    def __init__(self, responder: Responder) -> None:
        super().__init__()
        self.responder = responder

    async def complete(self, request: LlmRequest) -> LlmResponse:
        self.requests.append(request)
        body = json.loads(request.payload.input)
        output = self.responder(len(self.requests), body)  # may raise to simulate an API error
        return LlmResponse(
            output=output,
            model=request.spec.model,
            stop_reason="max_tokens" if output is CUT else "end_turn",
            usage=Usage(input_tokens=10, output_tokens=5),
        )


def answer(pairs: dict[str, str]) -> dict[str, Any]:
    return {"translations": [{"clause_id": k, "text_ko": v} for k, v in pairs.items()]}


def echo(_n: int, body: dict[str, Any]) -> dict[str, Any]:
    """Keeps every number, date and term of the source, so every check passes."""
    return answer({c["clause_id"]: c["text"] for c in body["clauses"]})


def good(_n: int, body: dict[str, Any]) -> dict[str, Any]:
    ok = {"VL-1": GOOD_EN, "AT-1": GOOD_ES}
    return answer({c["clause_id"]: ok[c["clause_id"]] for c in body["clauses"]})


def draft(no: str, body: str, language: str) -> ClauseDraft:
    return ClauseDraft(
        clause_no=no,
        display_no=no,
        heading=no,
        text=body,
        text_hash=hash_clause_text(body),
        language=language,
        page_from=1,
        page_to=1,
        bbox=None,
        needs_source_check=False,
    )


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
        for table in ("clause_translations", "clauses", "document_versions", "documents"):
            conn.execute(text(f"DELETE FROM {table}"))  # noqa: S608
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


@pytest.fixture
def factory() -> Iterator[async_sessionmaker[AsyncSession]]:
    eng = create_async_engine(
        os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_URL), poolclass=NullPool
    )
    yield async_sessionmaker(eng, expire_on_commit=False)


async def seed(
    factory: async_sessionmaker[AsyncSession], vid: uuid.UUID, drafts: list[ClauseDraft]
) -> None:
    async with factory() as session:
        await store_clauses(session, vid, drafts)
        await session.commit()


async def run(
    factory: async_sessionmaker[AsyncSession],
    vid: uuid.UUID,
    responder: Responder,
) -> tuple[TranslationSummary, Scripted, InMemoryCallLog]:
    backend = Scripted(responder)
    log = InMemoryCallLog()
    ctx = LlmContext(log=log, backend=backend, node="document.ingest")
    async with factory() as session:
        summary = await translate_document_clauses(session, vid, ctx=ctx)
        await session.commit()
    return summary, backend, log


async def rows(factory: async_sessionmaker[AsyncSession]) -> dict[str, ClauseTranslation]:
    async with factory() as session:
        found = (await session.execute(select(ClauseTranslation))).scalars().all()
    return {r.text_hash: r for r in found}


def mock_clauses() -> list[ClauseDraft]:
    return [
        draft("VL-1", EN_TEXT, "en"),
        draft("AT-1", ES_TEXT, "es"),
        draft("KO-1", KO_TEXT, "ko"),
    ]


async def test_translates_vl_en_and_at_es_and_skips_korean(
    factory: async_sessionmaker[AsyncSession], version_id: uuid.UUID
) -> None:
    await seed(factory, version_id, mock_clauses())

    def responder(_n: int, body: dict[str, Any]) -> dict[str, Any]:
        lang = body["source_language"]
        return answer(
            {c["clause_id"]: GOOD_EN if lang == "en" else GOOD_ES for c in body["clauses"]}
        )

    summary, backend, _ = await run(factory, version_id, responder)
    assert summary == TranslationSummary(work=2, reuse=0, failed=0, check_failed=0)
    assert len(backend.requests) == 2  # one per language; the Korean clause is never sent
    sent = " ".join(r.payload.input for r in backend.requests)
    assert "이미 한국어" not in sent
    stored = await rows(factory)
    assert set(stored) == {hash_clause_text(EN_TEXT), hash_clause_text(ES_TEXT)}
    assert {r.status for r in stored.values()} == {"done"}
    assert stored[hash_clause_text(EN_TEXT)].text == GOOD_EN
    assert stored[hash_clause_text(EN_TEXT)].target_lang == "ko"


async def test_payload_carries_glossary_and_defined_terms(
    factory: async_sessionmaker[AsyncSession], version_id: uuid.UUID
) -> None:
    defining = 'MOCK. "Plant" means the mock solar plant of 10 MW.'
    using = "MOCK. The Plant shall reach 5 MW."
    await seed(factory, version_id, [draft("D-1", defining, "en"), draft("D-2", using, "en")])
    _, backend, _ = await run(factory, version_id, echo)
    request = backend.requests[0]
    assert "Long-stop Date" in request.payload.fixed_context  # confirmed -> fixed_terms
    body = json.loads(request.payload.input)
    assert "Plant" in body["defined_terms"]
    assert len(request.payload.input) < 5000  # excerpts only


async def test_same_hash_is_not_translated_again(
    factory: async_sessionmaker[AsyncSession], version_id: uuid.UUID
) -> None:
    await seed(factory, version_id, mock_clauses())
    first, _, _ = await run(factory, version_id, good)
    second, backend, log = await run(factory, version_id, good)
    assert first.work == 2
    assert second == TranslationSummary(work=0, reuse=2, failed=0, check_failed=0)
    assert backend.requests == []
    assert log.records == []


async def test_identical_text_in_one_document_is_translated_once(
    factory: async_sessionmaker[AsyncSession], version_id: uuid.UUID
) -> None:
    await seed(factory, version_id, [draft("A-1", ES_TEXT, "es"), draft("A-2", ES_TEXT, "es")])
    summary, backend, _ = await run(factory, version_id, echo)
    assert summary.work == 1
    assert len(json.loads(backend.requests[0].payload.input)["clauses"]) == 1


async def test_missing_number_is_regenerated_once_then_check_failed(
    factory: async_sessionmaker[AsyncSession], version_id: uuid.UUID
) -> None:
    await seed(factory, version_id, [draft("AT-1", ES_TEXT, "es")])
    bad = "지급 기한이 있고 위약금은 계약의 2,5%이다."  # lost "45"
    summary, backend, log = await run(factory, version_id, lambda n, b: answer({"AT-1": bad}))
    assert summary == TranslationSummary(work=0, reuse=0, failed=0, check_failed=1)
    assert len(backend.requests) == 2  # first try plus exactly one regeneration
    second = json.loads(backend.requests[1].payload.input)
    assert second["feedback"]["AT-1"] == ["number_missing: 45"]
    assert "feedback" not in json.loads(backend.requests[0].payload.input)
    stored = (await rows(factory))[hash_clause_text(ES_TEXT)]
    assert stored.status == "check_failed"
    assert stored.text is None  # the rejected text is not kept; the screen shows the original
    assert stored.check_notes["issues"][0]["kind"] == "number_missing"
    assert [r.outcome for r in log.records] == ["ok", "ok"]  # every call leaves a record
    assert {r.task for r in log.records} == {"translate_clauses"}


async def test_regeneration_that_fixes_the_clause_is_ok(
    factory: async_sessionmaker[AsyncSession], version_id: uuid.UUID
) -> None:
    await seed(factory, version_id, [draft("AT-1", ES_TEXT, "es")])

    def responder(n: int, _b: dict[str, Any]) -> dict[str, Any]:
        return answer({"AT-1": "위약금은 계약의 2,5%이다." if n == 1 else GOOD_ES})

    summary, backend, _ = await run(factory, version_id, responder)
    assert summary == TranslationSummary(work=1, reuse=0, failed=0, check_failed=0)
    assert len(backend.requests) == 2
    stored = (await rows(factory))[hash_clause_text(ES_TEXT)]
    assert (stored.status, stored.text, stored.check_notes) == ("done", GOOD_ES, None)


async def test_only_failing_clauses_are_regenerated(
    factory: async_sessionmaker[AsyncSession], version_id: uuid.UUID
) -> None:
    await seed(
        factory,
        version_id,
        [draft("A-1", ES_TEXT, "es"), draft("A-2", "MOCK. Plazo 7 días.", "es")],
    )

    def responder(n: int, body: dict[str, Any]) -> dict[str, Any]:
        if n == 1:
            return answer({"A-1": GOOD_ES, "A-2": "기한이 있다."})
        return answer({"A-2": "기한은 7일이다."})

    summary, backend, _ = await run(factory, version_id, responder)
    assert summary.work == 2
    assert [c["clause_id"] for c in json.loads(backend.requests[1].payload.input)["clauses"]] == [
        "A-2"
    ]


async def test_confirmed_glossary_term_not_used_is_check_failed_but_draft_is_free(
    factory: async_sessionmaker[AsyncSession], version_id: uuid.UUID
) -> None:
    confirmed = "MOCK. The Availability is measured yearly."
    draft_only = "MOCK. Force Majeure excuses the delay of 5 days."
    await seed(factory, version_id, [draft("G-1", confirmed, "en"), draft("G-2", draft_only, "en")])

    def responder(_n: int, body: dict[str, Any]) -> dict[str, Any]:
        said = {"G-1": "이용 가능도는 매년 측정된다.", "G-2": "천재지변은 5일의 지연을 면책한다."}
        return answer({c["clause_id"]: said[c["clause_id"]] for c in body["clauses"]})

    summary, _, _ = await run(factory, version_id, responder)
    assert (summary.work, summary.check_failed) == (1, 1)
    stored = await rows(factory)
    assert (
        stored[hash_clause_text(confirmed)].check_notes["issues"][0]["kind"] == "glossary_violation"
    )
    assert stored[hash_clause_text(draft_only)].status == "done"


async def test_original_term_must_follow_first_use_in_the_request(
    factory: async_sessionmaker[AsyncSession], version_id: uuid.UUID
) -> None:
    await seed(factory, version_id, [draft("G-1", "MOCK. The Availability is 90%.", "en")])

    def responder(n: int, _b: dict[str, Any]) -> dict[str, Any]:
        good = "가용률(Availability)은 90%이다."
        return answer({"G-1": "가용률은 90%이다." if n == 1 else good})

    summary, backend, _ = await run(factory, version_id, responder)
    assert summary.work == 1 and len(backend.requests) == 2
    feedback = json.loads(backend.requests[1].payload.input)["feedback"]
    assert feedback["G-1"] == ["original_term_missing: Availability"]


def test_annotation_check_only_first_clause_and_only_confirmed() -> None:
    avail = GlossaryEntry(
        term="Availability", ko="가용률", lang="en", source="t", status="confirmed"
    )
    force = GlossaryEntry(
        term="Force Majeure", ko="불가항력", lang="en", source="t", status="draft"
    )
    pairs: list[tuple[str, str | None]] = [
        ("The Availability and Force Majeure", "가용률(Availability)과 불가항력"),
        ("Availability again", "가용률"),  # not the first use: no annotation needed
        ("Availability third", None),
    ]
    assert check_original_term_annotation(pairs, [avail, force]) == [[], [], []]
    bad = [("The Availability", "가용률")]
    issues = check_original_term_annotation(bad, [avail])
    assert issues[0][0].kind == "original_term_missing"


async def test_llm_failure_is_counted_not_raised_and_is_retried_next_run(
    factory: async_sessionmaker[AsyncSession], version_id: uuid.UUID
) -> None:
    await seed(factory, version_id, [draft("AT-1", ES_TEXT, "es")])

    def broken(_n: int, _b: dict[str, Any]) -> Any:
        raise RuntimeError("api down")

    summary, backend, log = await run(factory, version_id, broken)
    assert summary == TranslationSummary(work=0, reuse=0, failed=1, check_failed=0)
    assert len(backend.requests) == 1  # a failed call is not regenerated
    assert [r.outcome for r in log.records] == ["error"]
    stored = (await rows(factory))[hash_clause_text(ES_TEXT)]
    assert (stored.status, stored.text) == ("failed", None)

    again, _, _ = await run(factory, version_id, lambda n, b: answer({"AT-1": GOOD_ES}))
    assert again == TranslationSummary(work=1, reuse=0, failed=0, check_failed=0)
    assert len(await rows(factory)) == 1  # the failed row was updated, not duplicated


def _write_row_meanwhile(engine: Engine, status: str, text_value: str | None) -> None:
    """Another job (a sibling version with the same clause text) stores the same key while
    this job waits for the model."""
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO clause_translations (text_hash, target_lang, text, status, "
                "prompt_version) VALUES (:h, 'ko', :t, :s, :p)"
            ),
            {
                "h": hash_clause_text(ES_TEXT),
                "t": text_value,
                "s": status,
                "p": current_prompt_version(),
            },
        )


async def test_failure_does_not_collide_with_or_overwrite_a_row_written_meanwhile(
    factory: async_sessionmaker[AsyncSession], version_id: uuid.UUID, engine: Engine
) -> None:
    await seed(factory, version_id, [draft("AT-1", ES_TEXT, "es")])

    def other_job_finished_first(_n: int, _b: dict[str, Any]) -> Any:
        _write_row_meanwhile(engine, "done", GOOD_ES)
        raise RuntimeError("api down")

    summary, _, _ = await run(factory, version_id, other_job_finished_first)
    assert summary.failed == 1
    stored = await rows(factory)
    assert len(stored) == 1
    kept = stored[hash_clause_text(ES_TEXT)]
    assert (kept.status, kept.text) == ("done", GOOD_ES)


async def test_success_replaces_a_failure_written_meanwhile(
    factory: async_sessionmaker[AsyncSession], version_id: uuid.UUID, engine: Engine
) -> None:
    await seed(factory, version_id, [draft("AT-1", ES_TEXT, "es")])

    def other_job_failed_first(_n: int, _b: dict[str, Any]) -> Any:
        _write_row_meanwhile(engine, "failed", None)
        return answer({"AT-1": GOOD_ES})

    summary, _, _ = await run(factory, version_id, other_job_failed_first)
    assert summary.work == 1
    stored = await rows(factory)
    assert len(stored) == 1
    replaced = stored[hash_clause_text(ES_TEXT)]
    assert (replaced.status, replaced.text) == ("done", GOOD_ES)


async def test_refusal_counts_as_failed(
    factory: async_sessionmaker[AsyncSession], version_id: uuid.UUID
) -> None:
    await seed(factory, version_id, [draft("AT-1", ES_TEXT, "es")])

    class Refusing(Scripted):
        async def complete(self, request: LlmRequest) -> LlmResponse:
            self.requests.append(request)
            return LlmResponse(
                output=None,
                model="m",
                stop_reason="refusal",
                usage=Usage(input_tokens=1, output_tokens=1),
            )

    backend = Refusing(echo)
    ctx = LlmContext(log=InMemoryCallLog(), backend=backend)
    async with factory() as session:
        summary = await translate_document_clauses(session, version_id, ctx=ctx)
    assert summary.failed == 1


async def test_database_errors_are_not_swallowed(
    factory: async_sessionmaker[AsyncSession], version_id: uuid.UUID
) -> None:
    ctx = LlmContext(log=InMemoryCallLog(), backend=Scripted(echo))
    async with factory() as session:
        with pytest.raises(NoResultFound):
            await translate_document_clauses(session, uuid.uuid4(), ctx=ctx)

    await seed(factory, version_id, [draft("AT-1", ES_TEXT, "es")])
    async with factory() as session:

        async def boom() -> None:
            raise RuntimeError("db down")

        session.flush = boom  # type: ignore[method-assign]
        with pytest.raises(RuntimeError, match="db down"):
            await translate_document_clauses(session, version_id, ctx=ctx)


async def test_twenty_one_clauses_make_two_calls(
    factory: async_sessionmaker[AsyncSession], version_id: uuid.UUID
) -> None:
    drafts = [draft(f"N-{i:02d}", f"MOCK. Plazo de {i + 100} días.", "es") for i in range(21)]
    await seed(factory, version_id, drafts)
    summary, backend, _ = await run(factory, version_id, echo)
    sizes = sorted(len(json.loads(r.payload.input)["clauses"]) for r in backend.requests)
    assert sizes == [1, 20]
    assert summary.work == 21


async def test_clause_missing_from_the_answer_is_regenerated(
    factory: async_sessionmaker[AsyncSession], version_id: uuid.UUID
) -> None:
    await seed(
        factory,
        version_id,
        [draft("A-1", ES_TEXT, "es"), draft("A-2", "MOCK. Plazo 7 días.", "es")],
    )

    def responder(n: int, body: dict[str, Any]) -> dict[str, Any]:
        if n == 1:
            return answer({"A-1": GOOD_ES})  # A-2 is missing
        return answer({"A-2": "기한은 7일이다."})

    summary, backend, _ = await run(factory, version_id, responder)
    assert (summary.work, summary.check_failed) == (2, 0)
    assert len(backend.requests) == 2


async def test_invented_clause_id_invalidates_the_answer_and_ends_check_failed(
    factory: async_sessionmaker[AsyncSession], version_id: uuid.UUID
) -> None:
    await seed(factory, version_id, [draft("A-1", ES_TEXT, "es")])
    summary, backend, _ = await run(
        factory, version_id, lambda n, b: answer({"A-1": GOOD_ES, "X-9": "지어낸 조항"})
    )
    assert summary == TranslationSummary(work=0, reuse=0, failed=0, check_failed=1)
    assert len(backend.requests) == 2


async def test_single_clause_retry_sends_only_that_clause_and_retries_check_failed(
    factory: async_sessionmaker[AsyncSession], version_id: uuid.UUID
) -> None:
    other = "MOCK. El plazo de entrega es de 30 días."
    await seed(factory, version_id, [draft("AT-1", ES_TEXT, "es"), draft("AT-2", other, "es")])

    def drops_numbers(_n: int, body: dict[str, Any]) -> dict[str, Any]:
        return answer({c["clause_id"]: "숫자 없는 번역" for c in body["clauses"]})

    first, _, _ = await run(factory, version_id, drops_numbers)
    assert first.check_failed == 2

    async with factory() as session:
        from covlens.db.models.documents import Clause

        target = (
            await session.execute(select(Clause).where(Clause.clause_no == "AT-1"))
        ).scalar_one()
    backend = Scripted(lambda _n, body: answer({c["clause_id"]: GOOD_ES for c in body["clauses"]}))
    ctx = LlmContext(log=InMemoryCallLog(), backend=backend, node="clause.translate")
    async with factory() as session:
        again = await translate_document_clauses(
            session, version_id, ctx=ctx, only_clause_id=target.id
        )
        await session.commit()

    assert again == TranslationSummary(work=1)
    assert len(backend.requests) == 1
    assert json.loads(backend.requests[0].payload.input)["clauses"][0]["clause_id"] == "AT-1"
    assert len(json.loads(backend.requests[0].payload.input)["clauses"]) == 1
    stored = await rows(factory)
    assert stored[hash_clause_text(ES_TEXT)].status == "done"
    assert stored[hash_clause_text(other)].status == "check_failed"  # untouched


def _sizes(backend: Scripted) -> list[int]:
    return [len(json.loads(r.payload.input)["clauses"]) for r in backend.requests]


def _twenty() -> list[ClauseDraft]:
    return [draft(f"N-{i:02d}", f"MOCK. Plazo de {i + 100} días.", "es") for i in range(20)]


async def test_batch_cut_at_max_tokens_is_split_in_halves_and_passes(
    factory: async_sessionmaker[AsyncSession], version_id: uuid.UUID
) -> None:
    await seed(factory, version_id, _twenty())

    def responder(_n: int, body: dict[str, Any]) -> Any:
        return CUT if len(body["clauses"]) > 10 else echo(_n, body)

    summary, backend, log = await run(factory, version_id, responder)
    assert (summary.work, summary.failed, summary.check_failed) == (20, 0, 0)
    assert _sizes(backend) == [20, 10, 10]
    # Same prompt for every call, and all of them are recorded.
    assert len({r.payload.fixed_context for r in backend.requests}) == 1
    assert [r.outcome for r in log.records] == ["max_tokens", "ok", "ok"]


async def test_clause_cut_even_alone_is_the_only_failed_one(
    factory: async_sessionmaker[AsyncSession], version_id: uuid.UUID
) -> None:
    await seed(factory, version_id, _twenty())

    def responder(n: int, body: dict[str, Any]) -> Any:
        ids = [c["clause_id"] for c in body["clauses"]]
        return CUT if "N-03" in ids else echo(n, body)

    summary, backend, _ = await run(factory, version_id, responder)
    assert (summary.work, summary.failed, summary.check_failed) == (19, 1, 0)
    assert 1 in _sizes(backend)
    stored = await rows(factory)
    failed = [r for r in stored.values() if r.status == "failed"]
    assert len(failed) == 1
    assert failed[0].text_hash == hash_clause_text("MOCK. Plazo de 103 días.")


async def test_other_failures_are_not_split(
    factory: async_sessionmaker[AsyncSession], version_id: uuid.UUID
) -> None:
    await seed(factory, version_id, _twenty())

    def broken(_n: int, _b: dict[str, Any]) -> Any:
        raise RuntimeError("api down")

    summary, backend, _ = await run(factory, version_id, broken)
    assert summary.failed == 20
    assert _sizes(backend) == [20]


async def test_invalid_output_is_not_split(
    factory: async_sessionmaker[AsyncSession], version_id: uuid.UUID
) -> None:
    await seed(factory, version_id, _twenty())
    summary, backend, log = await run(factory, version_id, lambda n, b: {"nope": 1})
    assert summary.failed == 20
    assert _sizes(backend) == [20]
    assert [r.outcome for r in log.records] == ["invalid_output"]


async def test_split_calls_are_capped_and_the_rest_fails(
    factory: async_sessionmaker[AsyncSession], version_id: uuid.UUID
) -> None:
    await seed(factory, version_id, _twenty())
    summary, backend, _ = await run(factory, version_id, lambda n, b: CUT)
    # 1 original batch: 2 * 1 + 10 = 12 extra calls at most.
    assert len(backend.requests) <= 1 + 12 + 1
    assert len(backend.requests) < 20  # not one call per clause
    assert summary.failed == 20


async def test_regeneration_round_splits_too(
    factory: async_sessionmaker[AsyncSession], version_id: uuid.UUID
) -> None:
    await seed(factory, version_id, _twenty())
    state = {"first": True}

    def responder(n: int, body: dict[str, Any]) -> Any:
        if state["first"]:
            state["first"] = False
            return answer({c["clause_id"]: "숫자 없는 번역" for c in body["clauses"]})
        if len(body["clauses"]) > 10:
            return CUT
        assert "feedback" in body  # the split halves keep the feedback
        return echo(n, body)

    summary, backend, _ = await run(factory, version_id, responder)
    assert (summary.work, summary.failed, summary.check_failed) == (20, 0, 0)
    assert _sizes(backend) == [20, 20, 10, 10]
