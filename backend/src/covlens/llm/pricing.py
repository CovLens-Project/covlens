"""Price table (USD per 1M tokens). Single place for rates; cost is computed in code (rule 1).

Source: Orchestrator brief for E-01, checked 2026-12-16 against the Anthropic pricing page.
Not confirmed anywhere in the SDK or design docs, so treated as assumptions:
  - cache write price = input price (conservative);
  - Haiku cache read price = input price (conservative; only Sonnet's 0.10 is given).
"""

from dataclasses import dataclass
from decimal import Decimal

from covlens.llm.tasks import HAIKU, SONNET

_MILLION = Decimal(1_000_000)


@dataclass(frozen=True)
class Rates:
    input: Decimal
    output: Decimal
    cache_read: Decimal
    cache_write: Decimal


@dataclass(frozen=True)
class ModelPricing:
    standard: Rates
    # Applies when the whole prompt is above `long_prompt_tokens`.
    long_prompt_tokens: int | None = None
    long: Rates | None = None


def _rates(inp: str, out: str, cache_read: str | None = None) -> Rates:
    return Rates(Decimal(inp), Decimal(out), Decimal(cache_read or inp), Decimal(inp))


PRICING: dict[str, ModelPricing] = {
    HAIKU: ModelPricing(
        standard=_rates("0.10", "0.50"),
        long_prompt_tokens=100_000,
        long=_rates("0.50", "2.50"),
    ),
    SONNET: ModelPricing(standard=_rates("2.00", "10.00", cache_read="0.10")),
}


def cost_usd(
    model: str,
    *,
    fallback_model: str,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int,
    cache_write_tokens: int,
) -> Decimal:
    """Price by the answering model; an unlisted model uses the requested one's rates."""
    pricing = PRICING.get(model) or PRICING[fallback_model]
    prompt_tokens = input_tokens + cache_read_tokens + cache_write_tokens
    rates = pricing.standard
    if pricing.long and pricing.long_prompt_tokens and prompt_tokens > pricing.long_prompt_tokens:
        rates = pricing.long
    total = (
        rates.input * input_tokens
        + rates.output * output_tokens
        + rates.cache_read * cache_read_tokens
        + rates.cache_write * cache_write_tokens
    )
    return total / _MILLION
