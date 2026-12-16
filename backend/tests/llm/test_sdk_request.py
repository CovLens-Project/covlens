"""The request arguments the SDK backend builds, checked through a fake SDK client."""

from typing import Any

import pytest

from covlens.llm import LlmContext, LlmPayload, call
from covlens.llm.backend import LlmRequest
from covlens.llm.prompts import prompt_for
from covlens.llm.sdk import FALLBACK_BETA, AnthropicBackend, build_create_kwargs
from covlens.llm.tasks import TASKS, get_task

from .helpers import fake_sdk_client, sdk_message

FORBIDDEN = {"thinking", "temperature", "top_p", "top_k", "tool_choice", "tools", "output_format"}


def kwargs_for(task: str, **payload: str) -> dict[str, Any]:
    spec = get_task(task)
    request = LlmRequest(spec, prompt_for(spec).text, LlmPayload(**{"input": "in", **payload}))
    return build_create_kwargs(request)


@pytest.mark.parametrize("task", sorted(TASKS))
def test_effort_is_inside_output_config_and_no_forbidden_args(task: str) -> None:
    kw = kwargs_for(task)
    assert kw["output_config"]["effort"] == TASKS[task].effort
    assert kw["output_config"]["format"]["type"] == "json_schema"
    assert "effort" not in kw
    assert not FORBIDDEN & set(kw)
    assert kw["model"] == TASKS[task].model


@pytest.mark.parametrize("task", [t for t, s in TASKS.items() if s.is_sonnet])
def test_sonnet_requests_carry_fallback_and_beta(task: str) -> None:
    kw = kwargs_for(task)
    assert kw["fallbacks"] == "default"
    assert kw["betas"] == [FALLBACK_BETA] == ["server-side-fallback-2026-07-01"]


@pytest.mark.parametrize("task", [t for t, s in TASKS.items() if not s.is_sonnet])
def test_haiku_requests_have_no_fallback_or_beta(task: str) -> None:
    kw = kwargs_for(task)
    assert "fallbacks" not in kw
    assert "betas" not in kw


def test_cache_breakpoint_after_fixed_context() -> None:
    kw = kwargs_for("extract_rule", fixed_context="definitions")
    blocks = kw["messages"][0]["content"]
    assert blocks[0]["text"] == "definitions"
    assert blocks[0]["cache_control"] == {"type": "ephemeral"}
    assert "cache_control" not in blocks[1]  # per-run input comes after the breakpoint
    assert blocks[1]["text"] == "in"
    assert "cache_control" not in kw["system"][0]


def test_cache_breakpoint_on_system_when_no_fixed_context() -> None:
    kw = kwargs_for("extract_rule")
    assert kw["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert [b["text"] for b in kw["messages"][0]["content"]] == ["in"]


async def test_sdk_backend_end_to_end_with_fake_client(log) -> None:  # type: ignore[no-untyped-def]
    client, messages = fake_sdk_client(
        sdk_message(
            text=(
                '{"slot_key": "s", "metric": "m", "comparator": ">=", '
                '"threshold": {"value": "1"}, "quote": "q", "evidence_ids": ["c1"], '
                '"formula_id": null, "ambiguous": false}'
            ),
            model="claude-sonnet-5-5",
            input_tokens=1000,
            output_tokens=200,
            cache_read=5000,
            cache_write=None,  # the SDK may leave this unset
        )
    )
    ctx = LlmContext(log=log, backend=AnthropicBackend(client), node="n")
    out = await call("extract_rule_escalated", LlmPayload("x"), ctx=ctx)
    assert out.quote == "q"  # type: ignore[attr-defined]
    assert len(messages.calls) == 1
    row = log.records[0]
    assert (row.input_tokens, row.output_tokens, row.cache_read_tokens) == (1000, 200, 5000)
    assert row.cache_write_tokens == 0


async def test_sdk_backend_fallback_response_model_is_recorded(log) -> None:  # type: ignore[no-untyped-def]
    client, _ = fake_sdk_client(
        sdk_message(
            text=(
                '{"slot_key": "s", "metric": "m", "comparator": ">=", '
                '"threshold": {"value": "1"}, "quote": "q", "evidence_ids": ["c1"]}'
            ),
            model="claude-haiku-5-5",
        )
    )
    ctx = LlmContext(log=log, backend=AnthropicBackend(client))
    await call("extract_rule_escalated", LlmPayload("x"), ctx=ctx)
    assert log.records[0].requested_model == "claude-sonnet-5-5"
    assert log.records[0].model == "claude-haiku-5-5"


async def test_sdk_backend_reads_refusal_before_content(log) -> None:  # type: ignore[no-untyped-def]
    from covlens.llm import LlmRefused

    client, _ = fake_sdk_client(sdk_message(text="I can't help with that", stop_reason="refusal"))
    ctx = LlmContext(log=log, backend=AnthropicBackend(client))
    with pytest.raises(LlmRefused) as exc:
        await call("extract_rule", LlmPayload("x"), ctx=ctx)
    assert exc.value.escalate_to == "extract_rule_escalated"
    assert log.records[0].stop_reason == "refusal"


async def test_sdk_backend_truncated_json_is_max_tokens_failure(log) -> None:  # type: ignore[no-untyped-def]
    from covlens.llm import LlmFailed

    client, _ = fake_sdk_client(sdk_message(text='{"quote": "cu', stop_reason="max_tokens"))
    ctx = LlmContext(log=log, backend=AnthropicBackend(client))
    with pytest.raises(LlmFailed):
        await call("extract_rule", LlmPayload("x"), ctx=ctx)
    assert log.records[0].outcome == "max_tokens"
