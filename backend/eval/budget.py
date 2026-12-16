"""Cost preview and spending cap for the layers that call a model (10 §4).

The cap is checked before every call, so a run stops at most one call past the limit. Actual
usage is read back from `llm_calls`, not from this counter, so the report matches the table
the product itself writes (Q-04).
"""

import uuid
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from covlens.db.models import LlmCall
from covlens.llm.backend import LlmPayload
from covlens.llm.calllog import CallLog, CallRecord
from covlens.llm.pricing import cost_usd
from covlens.llm.prompts import prompt_for
from covlens.llm.tasks import get_task

CHARS_PER_TOKEN = 3  # low on purpose: the preview should not understate the cost
OUTPUT_TOKENS_PER_CLAUSE = 40  # one label row
OUTPUT_TOKENS_PER_RULE = 600
OUTPUT_TOKENS_PER_RULE_ESCALATED = 900


class BudgetExceeded(Exception):
    def __init__(self, spent: Decimal, budget: Decimal) -> None:
        super().__init__(f"EVAL_BUDGET_USD exceeded: spent {spent:.4f} of {budget:.2f} USD")
        self.spent = spent
        self.budget = budget


class BudgetGuard:
    def __init__(self, budget: Decimal) -> None:
        self.budget = budget
        self.spent = Decimal(0)

    def check(self) -> None:
        if self.spent >= self.budget:
            raise BudgetExceeded(self.spent, self.budget)


class GuardedLog:
    """CallLog wrapper that adds each call's cost to the guard after the row is written."""

    def __init__(self, inner: CallLog, guard: BudgetGuard) -> None:
        self._inner = inner
        self._guard = guard

    async def spent_usd(self, run_id: uuid.UUID) -> Decimal:
        return await self._inner.spent_usd(run_id)

    async def record(self, record: CallRecord) -> None:
        await self._inner.record(record)
        self._guard.spent += record.cost_usd or Decimal(0)


class TaskEstimate(BaseModel):
    task: str
    model: str
    calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal


def estimate_task(task: str, payloads: list[LlmPayload], output_tokens: int) -> TaskEstimate:
    """`output_tokens` is the total expected over all calls (the layer knows its own shape)."""
    spec = get_task(task)
    prompt_chars = len(prompt_for(spec).text)
    chars = sum(len(p.input) + len(p.fixed_context) + prompt_chars for p in payloads)
    tokens_in = chars // CHARS_PER_TOKEN
    return TaskEstimate(
        task=task,
        model=spec.model,
        calls=len(payloads),
        input_tokens=tokens_in,
        output_tokens=output_tokens,
        cost_usd=cost_usd(
            spec.model,
            fallback_model=spec.model,
            input_tokens=tokens_in,
            output_tokens=output_tokens,
            cache_read_tokens=0,
            cache_write_tokens=0,
        ),
    )


class UsageRow(BaseModel):
    task: str
    calls: int
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cost_usd: Decimal


def actual_usage(session: Session, node: str) -> list[UsageRow]:
    rows = session.execute(
        select(
            LlmCall.task,
            func.count(),
            func.coalesce(func.sum(LlmCall.input_tokens), 0),
            func.coalesce(func.sum(LlmCall.output_tokens), 0),
            func.coalesce(func.sum(LlmCall.cache_read_tokens), 0),
            func.coalesce(func.sum(LlmCall.cost_usd), 0),
        )
        .where(LlmCall.node == node)
        .group_by(LlmCall.task)
        .order_by(LlmCall.task)
    ).all()
    return [
        UsageRow(
            task=r[0],
            calls=r[1],
            input_tokens=int(r[2]),
            output_tokens=int(r[3]),
            cache_read_tokens=int(r[4]),
            cost_usd=Decimal(r[5]),
        )
        for r in rows
    ]
