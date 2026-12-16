import logging
import uuid
from decimal import Decimal

import pytest

from covlens.llm import LlmFailed, LlmPayload, LlmRefused, call
from covlens.llm.backend import Usage
from covlens.llm.fake import FakeReply
from covlens.llm.schemas import RuleDraft, Threshold
from covlens.llm.tasks import HAIKU, SONNET

SECRET_TEXT = "CONFIDENTIAL-CLAUSE-TEXT-7731"


def _draft(quote: str, evidence_ids: list[str] | None = None) -> RuleDraft:
    # E-03 made these fields required; the client tests only care about the call path.
    return RuleDraft(
        slot_key="s",
        metric="m",
        comparator=">=",
        threshold=Threshold(value="1"),
        quote=quote,
        evidence_ids=evidence_ids or ["c1"],
    )


_DRAFT_JSON = (
    '{"slot_key": "s", "metric": "m", "comparator": ">=", "threshold": {"value": "1"}, '
    '"quote": "q", "evidence_ids": ["c9"]}'
)


async def test_ok_call_returns_validated_model_and_logs_one_row(make_ctx, log) -> None:  # type: ignore[no-untyped-def]
    run_id = uuid.uuid4()
    ctx = make_ctx(run_id=run_id, evidence_ids=["e1", "e2"])
    out = await call("extract_rule", LlmPayload(SECRET_TEXT, fixed_context="defs"), ctx=ctx)
    assert isinstance(out, RuleDraft)
    (row,) = log.records
    assert (row.run_id, row.node, row.task) == (run_id, "test_node", "extract_rule")
    assert (row.requested_model, row.model) == (HAIKU, HAIKU)
    assert row.outcome == "ok" and row.stop_reason == "end_turn"
    assert row.evidence_ids == ["e1", "e2"]
    assert row.prompt_version and row.latency_ms is not None


async def test_refusal_on_haiku_task_signals_escalated_task(make_ctx, fake, log) -> None:  # type: ignore[no-untyped-def]
    fake.queue("extract_rule", FakeReply.refusal())
    with pytest.raises(LlmRefused) as exc:
        await call("extract_rule", LlmPayload("x"), ctx=make_ctx())
    assert exc.value.escalate_to == "extract_rule_escalated"
    assert exc.value.needs_human is False
    assert log.records[0].outcome == "refused"
    assert log.records[0].stop_reason == "refusal"


async def test_refusal_on_sonnet_task_signals_human_review(make_ctx, fake, log) -> None:  # type: ignore[no-untyped-def]
    fake.queue("extract_rule_escalated", FakeReply.refusal())
    with pytest.raises(LlmRefused) as exc:
        await call("extract_rule_escalated", LlmPayload("x"), ctx=make_ctx())
    assert exc.value.escalate_to is None
    assert exc.value.needs_human is True


async def test_refusal_on_haiku_task_without_escalation_needs_human(make_ctx, fake) -> None:  # type: ignore[no-untyped-def]
    fake.queue("classify_clauses", FakeReply.refusal())
    with pytest.raises(LlmRefused) as exc:
        await call("classify_clauses", LlmPayload("x"), ctx=make_ctx())
    assert exc.value.escalate_to is None
    assert exc.value.needs_human is True


async def test_refusal_content_is_not_read(make_ctx, fake) -> None:  # type: ignore[no-untyped-def]
    fake.queue("extract_rule", FakeReply.refusal(output=_draft("should be ignored")))
    with pytest.raises(LlmRefused):
        await call("extract_rule", LlmPayload("x"), ctx=make_ctx())


async def test_max_tokens_is_a_failure_with_signal(make_ctx, fake, log) -> None:  # type: ignore[no-untyped-def]
    fake.queue("extract_rule", FakeReply.max_tokens(output='{"quote": "cut'))
    with pytest.raises(LlmFailed) as exc:
        await call("extract_rule", LlmPayload("x"), ctx=make_ctx())
    assert exc.value.escalate_to == "extract_rule_escalated"
    assert log.records[0].outcome == "max_tokens"
    assert log.records[0].stop_reason == "max_tokens"


async def test_schema_mismatch_is_a_failure_with_signal(make_ctx, fake, log) -> None:  # type: ignore[no-untyped-def]
    fake.queue("extract_rule", FakeReply(output={"unexpected": 1}))
    with pytest.raises(LlmFailed) as exc:
        await call("extract_rule", LlmPayload("x"), ctx=make_ctx())
    assert exc.value.outcome == "invalid_output"
    assert exc.value.escalate_to == "extract_rule_escalated"
    assert log.records[0].outcome == "invalid_output"
    assert log.records[0].input_tokens == 100  # usage is still recorded


async def test_json_string_output_is_validated(make_ctx, fake) -> None:  # type: ignore[no-untyped-def]
    fake.queue("extract_rule", FakeReply(output=_DRAFT_JSON))
    out = await call("extract_rule", LlmPayload("x"), ctx=make_ctx())
    assert isinstance(out, RuleDraft) and out.evidence_ids == ["c9"]


async def test_api_error_is_logged_and_wrapped(make_ctx, fake, log) -> None:  # type: ignore[no-untyped-def]
    fake.queue("hypotheses", FakeReply(error=RuntimeError("boom")))
    with pytest.raises(LlmFailed) as exc:
        await call("hypotheses", LlmPayload("x"), ctx=make_ctx())
    assert isinstance(exc.value.__cause__, RuntimeError)
    assert log.records[0].outcome == "error"
    assert log.records[0].model is None


async def test_fallback_model_is_recorded_and_priced_by_actual_model(make_ctx, fake, log) -> None:  # type: ignore[no-untyped-def]
    usage = Usage(input_tokens=100_000, output_tokens=100_000)
    fake.queue("extract_rule_escalated", FakeReply(model=HAIKU, usage=usage))
    await call("extract_rule_escalated", LlmPayload("x"), ctx=make_ctx())
    (row,) = log.records
    assert row.requested_model == SONNET
    assert row.model == HAIKU  # actual answering model, not the requested one
    assert row.cost_usd == Decimal("0.06")  # Haiku 0.01 + 0.05, not Sonnet 1.20


async def test_unlisted_fallback_model_uses_requested_rates(make_ctx, fake, log) -> None:  # type: ignore[no-untyped-def]
    usage = Usage(input_tokens=1_000_000)
    fake.queue("compare_interpretations", FakeReply(model="some-other-model", usage=usage))
    await call("compare_interpretations", LlmPayload("x"), ctx=make_ctx())
    assert log.records[0].model == "some-other-model"
    assert log.records[0].cost_usd == Decimal("2.00")


async def test_tokens_and_cost_recorded(make_ctx, fake, log) -> None:  # type: ignore[no-untyped-def]
    usage = Usage(
        input_tokens=1_000_000,
        output_tokens=1_000_000,
        cache_read_tokens=1_000_000,
        cache_write_tokens=1_000_000,
    )
    fake.queue("compare_interpretations", FakeReply(usage=usage))
    await call("compare_interpretations", LlmPayload("x"), ctx=make_ctx())
    row = log.records[0]
    assert (row.input_tokens, row.output_tokens) == (1_000_000, 1_000_000)
    assert (row.cache_read_tokens, row.cache_write_tokens) == (1_000_000, 1_000_000)
    # Sonnet: input 2.00 + output 10.00 + cache read 0.10 + cache write 2.00 (assumed = input)
    assert row.cost_usd == Decimal("14.10")


async def test_long_prompt_uses_haiku_higher_rates(make_ctx, fake, log) -> None:  # type: ignore[no-untyped-def]
    fake.queue("classify_clauses", FakeReply(usage=Usage(input_tokens=100_001)))
    await call("classify_clauses", LlmPayload("x"), ctx=make_ctx())
    assert log.records[0].cost_usd == Decimal("100001") * Decimal("0.50") / Decimal(1_000_000)


async def test_record_holds_no_prompt_or_response_text(make_ctx, fake, log) -> None:  # type: ignore[no-untyped-def]
    fake.queue("extract_rule", FakeReply(output=_draft("RESPONSE-TEXT-9912")))
    await call("extract_rule", LlmPayload(SECRET_TEXT, fixed_context="CTX-5521"), ctx=make_ctx())
    dumped = log.records[0].model_dump_json()
    for text in (SECRET_TEXT, "CTX-5521", "RESPONSE-TEXT-9912"):
        assert text not in dumped


def _budget_warnings(caplog) -> list[logging.LogRecord]:  # type: ignore[no-untyped-def]
    return [r for r in caplog.records if r.getMessage() == "llm budget exceeded"]


async def test_budget_overrun_warns_but_still_calls_and_records(
    make_ctx, fake, log, caplog
) -> None:  # type: ignore[no-untyped-def]
    run_id = uuid.uuid4()
    fake.queue("compare_interpretations", FakeReply(usage=Usage(input_tokens=1_000_000)))
    ctx = make_ctx(run_id=run_id, budget_usd=1.0)
    await call("compare_interpretations", LlmPayload(SECRET_TEXT), ctx=ctx)  # spends 2.00
    assert not _budget_warnings(caplog)  # under budget before the first call
    calls_before = len(fake.requests)
    with caplog.at_level(logging.WARNING, logger="covlens.llm.client"):
        out = await call("classify_clauses", LlmPayload(SECRET_TEXT), ctx=ctx)
    assert out is not None
    assert len(fake.requests) == calls_before + 1  # D-12: the model was still called
    assert log.records[-1].task == "classify_clauses" and log.records[-1].outcome == "ok"
    assert all(r.outcome != "budget_exceeded" for r in log.records)
    (warning,) = _budget_warnings(caplog)
    assert warning.levelno == logging.WARNING
    assert (warning.run_id, warning.task) == (str(run_id), "classify_clauses")  # type: ignore[attr-defined]
    assert warning.spent_usd == "2.00" and warning.budget_usd == "1.0"  # type: ignore[attr-defined]
    assert SECRET_TEXT not in caplog.text


async def test_no_budget_warning_under_budget(make_ctx, fake, caplog) -> None:  # type: ignore[no-untyped-def]
    run_id = uuid.uuid4()
    ctx = make_ctx(run_id=run_id, budget_usd=1.0)
    with caplog.at_level(logging.WARNING, logger="covlens.llm.client"):
        await call("classify_clauses", LlmPayload("x"), ctx=ctx)
        await call("classify_clauses", LlmPayload("x"), ctx=ctx)
    assert not _budget_warnings(caplog)


async def test_budget_is_per_run(make_ctx, fake, caplog) -> None:  # type: ignore[no-untyped-def]
    fake.queue("compare_interpretations", FakeReply(usage=Usage(input_tokens=1_000_000)))
    with caplog.at_level(logging.WARNING, logger="covlens.llm.client"):
        await call(
            "compare_interpretations",
            LlmPayload("x"),
            ctx=make_ctx(run_id=uuid.uuid4(), budget_usd=1.0),
        )
        # Another run starts with a clean budget: no warning.
        await call(
            "classify_clauses", LlmPayload("x"), ctx=make_ctx(run_id=uuid.uuid4(), budget_usd=1.0)
        )
    assert not _budget_warnings(caplog)


async def test_budget_defaults_from_settings(make_ctx, fake, monkeypatch, caplog) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("LLM_BUDGET_USD_PER_RUN", "1.5")
    from covlens.settings import get_settings

    get_settings.cache_clear()
    try:
        run_id = uuid.uuid4()
        fake.queue("compare_interpretations", FakeReply(usage=Usage(input_tokens=1_000_000)))
        await call("compare_interpretations", LlmPayload("x"), ctx=make_ctx(run_id=run_id))
        with caplog.at_level(logging.WARNING, logger="covlens.llm.client"):
            await call("classify_clauses", LlmPayload("x"), ctx=make_ctx(run_id=run_id))
        (warning,) = _budget_warnings(caplog)
        assert warning.budget_usd == "1.5"  # type: ignore[attr-defined]
    finally:
        get_settings.cache_clear()


async def test_default_backend_is_fake_without_api_key(monkeypatch, log) -> None:  # type: ignore[no-untyped-def]
    from covlens.llm import LlmContext
    from covlens.llm.client import _default_backend
    from covlens.llm.fake import FakeBackend
    from covlens.settings import get_settings

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("LLM_BACKEND", "fake")
    get_settings.cache_clear()
    _default_backend.cache_clear()
    try:
        assert isinstance(_default_backend(), FakeBackend)
        await call("questions", LlmPayload("x"), ctx=LlmContext(log=log))
    finally:
        get_settings.cache_clear()
        _default_backend.cache_clear()


def test_anthropic_backend_requires_key(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from covlens.llm.sdk import AnthropicBackend
    from covlens.settings import Settings

    settings = Settings.model_construct(llm_backend="anthropic", anthropic_api_key=None)
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        AnthropicBackend.from_settings(settings)
