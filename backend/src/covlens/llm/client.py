"""`call(task, payload, ctx=...)`: the only way nodes reach an LLM (rule 5, 03 §6)."""

import logging
import time
import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from functools import lru_cache
from typing import TypeVar, cast

from pydantic import BaseModel, ValidationError

from covlens.llm.backend import LlmBackend, LlmPayload, LlmRequest, LlmResponse, Usage
from covlens.llm.calllog import CallLog, CallRecord
from covlens.llm.errors import LlmFailed, LlmRefused
from covlens.llm.fake import FakeBackend
from covlens.llm.pricing import cost_usd
from covlens.llm.prompts import prompt_for
from covlens.llm.sdk import AnthropicBackend
from covlens.llm.tasks import TaskSpec, get_task
from covlens.settings import Settings, get_settings

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

# Stop reasons other than a normal end are failures of the task, not partial answers.
_FAILED_STOP_REASONS = {"max_tokens": "max_tokens", "model_context_window_exceeded": "max_tokens"}


@dataclass
class LlmContext:
    """What the record needs. `backend` and `budget_usd` default from settings."""

    log: CallLog
    run_id: uuid.UUID | None = None
    node: str | None = None
    evidence_ids: list[str] = field(default_factory=list)
    backend: LlmBackend | None = None
    budget_usd: float | None = None


@lru_cache
def _default_backend() -> LlmBackend:
    settings = get_settings()
    return make_backend(settings)


def make_backend(settings: Settings) -> LlmBackend:
    if settings.llm_backend == "anthropic":
        return AnthropicBackend.from_settings(settings)
    return FakeBackend()


async def call(task: str, payload: LlmPayload, *, ctx: LlmContext) -> BaseModel:
    """Run one LLM task and return its validated output model.

    Raises LlmRefused or LlmFailed; each carries `escalate_to` /
    `needs_human` for the caller to act on. Every attempt leaves one `llm_calls` row.
    """
    spec = get_task(task)
    prompt = prompt_for(spec)
    budget = ctx.budget_usd if ctx.budget_usd is not None else get_settings().llm_budget_usd_per_run

    def record(outcome: str, **fields: object) -> CallRecord:
        return CallRecord(
            run_id=ctx.run_id,
            node=ctx.node,
            task=spec.name,
            requested_model=spec.model,
            prompt_version=prompt.version,
            outcome=outcome,
            evidence_ids=list(ctx.evidence_ids),
            **fields,
        )

    if ctx.run_id is not None:
        # D-12: overrun only warns. Blocking would make the same input's verdict table
        # depend on the budget.
        spent = await ctx.log.spent_usd(ctx.run_id)
        if spent >= budget:
            logger.warning(
                "llm budget exceeded",
                extra={
                    "run_id": str(ctx.run_id),
                    "task": spec.name,
                    "spent_usd": str(spent),
                    "budget_usd": str(budget),
                },
            )

    backend = ctx.backend or _default_backend()
    request = LlmRequest(spec=spec, system_prompt=prompt.text, payload=payload)
    started = time.monotonic()
    try:
        response = await backend.complete(request)
    except Exception as exc:
        latency = _ms(started)
        await ctx.log.record(record("error", latency_ms=latency))
        logger.warning(
            "llm call failed",
            extra={"task": spec.name, "run_id": _id(ctx.run_id), "error": type(exc).__name__},
        )
        raise LlmFailed(f"{spec.name}: API error {type(exc).__name__}", task=spec) from exc
    latency = _ms(started)

    outcome = "ok"
    parsed: BaseModel | None = None
    error: LlmRefused | LlmFailed | None = None
    # stop_reason first: refusal content must not be read as an answer.
    if response.stop_reason == "refusal":
        outcome = "refused"
        error = LlmRefused(f"{spec.name}: model refused", task=spec)
    elif response.stop_reason in _FAILED_STOP_REASONS:
        outcome = _FAILED_STOP_REASONS[response.stop_reason]
        error = LlmFailed(
            f"{spec.name}: stopped by {response.stop_reason}", task=spec, outcome=outcome
        )
    else:
        try:
            parsed = _validate(spec, response.output)
        except ValidationError as exc:
            outcome = "invalid_output"
            error = LlmFailed(
                f"{spec.name}: output does not match {spec.schema.__name__}",
                task=spec,
                outcome=outcome,
            )
            error.__cause__ = exc

    usage = response.usage
    await ctx.log.record(
        record(
            outcome,
            model=response.model,
            stop_reason=response.stop_reason,
            latency_ms=latency,
            cost_usd=_cost(spec, response, usage),
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_tokens=usage.cache_read_tokens,
            cache_write_tokens=usage.cache_write_tokens,
        )
    )
    logger.info(
        "llm call",
        extra={
            "task": spec.name,
            "run_id": _id(ctx.run_id),
            "model": response.model,
            "prompt_version": prompt.version,
            "outcome": outcome,
        },
    )
    if error is not None:
        raise error
    return cast(BaseModel, parsed)


def _validate(spec: TaskSpec, output: object | None) -> BaseModel:
    schema = spec.schema
    if isinstance(output, schema):
        return output
    if isinstance(output, str):
        return schema.model_validate_json(output)
    if isinstance(output, dict):
        return schema.model_validate(output)
    # Missing or foreign output: let Pydantic raise the same ValidationError.
    return schema.model_validate(None)


def _cost(spec: TaskSpec, response: LlmResponse, usage: Usage) -> Decimal:
    return cost_usd(
        response.model,
        fallback_model=spec.model,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_read_tokens=usage.cache_read_tokens,
        cache_write_tokens=usage.cache_write_tokens,
    )


def _ms(started: float) -> int:
    return round((time.monotonic() - started) * 1000)


def _id(value: uuid.UUID | None) -> str | None:
    return str(value) if value else None
