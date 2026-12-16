"""Anthropic SDK backend. The only module that knows SDK argument names (rule 5).

Argument names were checked against anthropic 2.21.0
(`resources/beta/messages/messages.py::AsyncMessages.create`): `fallbacks` and `betas`
exist only on the beta resource, so every call goes through `client.beta.messages`.

Why `create` with `output_config.format` and not `parse`: `parse` validates the text block
inside the SDK, so a refusal or a `max_tokens` cut (non-JSON or truncated text) raises a
validation error and hides `stop_reason` and `usage`. Here the response is read first and
the schema is validated afterwards in `call()` (03 §6: look at `stop_reason` first).
"""

from typing import Any

from anthropic import AsyncAnthropic, transform_schema

from covlens.llm.backend import LlmRequest, LlmResponse, Usage
from covlens.settings import Settings

SDK_MAX_RETRIES = 3  # 429 and 5xx retries are left to the SDK (03 §6)
FALLBACK_BETA = "server-side-fallback-2026-07-01"


def build_create_kwargs(request: LlmRequest) -> dict[str, Any]:
    """Arguments for `beta.messages.create`.

    No `thinking` (adaptive by default; Sonnet 5.5 rejects `disabled`), no sampling
    parameters, no forced `tool_choice` (03 §6).
    """
    spec = request.spec
    payload = request.payload
    system_block: dict[str, Any] = {"type": "text", "text": request.system_prompt}
    user_blocks: list[dict[str, Any]] = []
    cache_mark = {"type": "ephemeral"}
    # One cache breakpoint at the end of the stable prefix: system + fixed context.
    if payload.fixed_context:
        user_blocks.append(
            {"type": "text", "text": payload.fixed_context, "cache_control": cache_mark}
        )
    else:
        system_block["cache_control"] = cache_mark
    user_blocks.append({"type": "text", "text": payload.input})

    kwargs: dict[str, Any] = {
        "model": spec.model,
        "max_tokens": spec.max_tokens,
        "system": [system_block],
        "messages": [{"role": "user", "content": user_blocks}],
        "output_config": {
            "effort": spec.effort,
            "format": {"type": "json_schema", "schema": transform_schema(spec.schema)},
        },
    }
    if spec.is_sonnet:
        kwargs["betas"] = [FALLBACK_BETA]
        kwargs["fallbacks"] = "default"
    return kwargs


class AnthropicBackend:
    def __init__(self, client: AsyncAnthropic) -> None:
        self._client = client

    @classmethod
    def from_settings(cls, settings: Settings) -> "AnthropicBackend":
        key = settings.anthropic_api_key
        if key is None or not key.get_secret_value():
            raise ValueError("ANTHROPIC_API_KEY is required when LLM_BACKEND=anthropic")
        return cls(AsyncAnthropic(api_key=key.get_secret_value(), max_retries=SDK_MAX_RETRIES))

    async def complete(self, request: LlmRequest) -> LlmResponse:
        message = await self._client.beta.messages.create(**build_create_kwargs(request))
        usage = message.usage
        text = "".join(block.text for block in message.content if block.type == "text")
        return LlmResponse(
            output=text or None,
            model=str(message.model),
            stop_reason=message.stop_reason,
            usage=Usage(
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cache_read_tokens=usage.cache_read_input_tokens or 0,
                cache_write_tokens=usage.cache_creation_input_tokens or 0,
            ),
        )
