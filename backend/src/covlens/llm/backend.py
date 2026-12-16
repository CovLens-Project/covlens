"""Backend interface: what `call()` needs from the fake or the Anthropic SDK."""

from dataclasses import dataclass
from typing import Protocol

from covlens.llm.tasks import TaskSpec


class LlmPayload:
    """Input of one call. `fixed_context` is cacheable; `input` changes every run (03 §6)."""

    __slots__ = ("fixed_context", "input")

    def __init__(self, input: str, fixed_context: str = "") -> None:
        self.input = input
        self.fixed_context = fixed_context


@dataclass(frozen=True)
class LlmRequest:
    spec: TaskSpec
    system_prompt: str
    payload: LlmPayload


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0


@dataclass(frozen=True)
class LlmResponse:
    # Parsed model instance, or a raw dict the client still has to validate, or None.
    output: object | None
    model: str  # the model that actually answered; may differ from the request on fallback
    stop_reason: str | None
    usage: Usage


class LlmBackend(Protocol):
    async def complete(self, request: LlmRequest) -> LlmResponse: ...
