"""`llm_calls` writer and the per-run spend lookup (04 §2.7)."""

import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager
from decimal import Decimal
from typing import Protocol

import anyio.to_thread
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from covlens.db.models import LlmCall


class CallRecord(BaseModel):
    """One `llm_calls` row. Never holds prompt or response text."""

    run_id: uuid.UUID | None = None
    node: str | None = None
    task: str
    requested_model: str
    model: str | None = None
    prompt_version: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_read_tokens: int | None = None
    cache_write_tokens: int | None = None
    latency_ms: int | None = None
    stop_reason: str | None = None
    outcome: str
    cost_usd: Decimal | None = None
    evidence_ids: list[str] = Field(default_factory=list)


class CallLog(Protocol):
    async def spent_usd(self, run_id: uuid.UUID) -> Decimal: ...

    async def record(self, record: CallRecord) -> None: ...


class InMemoryCallLog:
    def __init__(self) -> None:
        self.records: list[CallRecord] = []

    async def spent_usd(self, run_id: uuid.UUID) -> Decimal:
        return sum(
            (r.cost_usd or Decimal(0) for r in self.records if r.run_id == run_id), Decimal(0)
        )

    async def record(self, record: CallRecord) -> None:
        self.records.append(record)


class SqlCallLog:
    """Writes with a short session of its own so the row survives a later rollback of the node."""

    def __init__(self, session_scope: Callable[[], AbstractContextManager[Session]]) -> None:
        self._scope = session_scope

    async def spent_usd(self, run_id: uuid.UUID) -> Decimal:
        return await anyio.to_thread.run_sync(self._spent, run_id)

    async def record(self, record: CallRecord) -> None:
        await anyio.to_thread.run_sync(self._insert, record)

    def _spent(self, run_id: uuid.UUID) -> Decimal:
        with self._scope() as session:
            total = session.execute(
                select(func.coalesce(func.sum(LlmCall.cost_usd), 0)).where(LlmCall.run_id == run_id)
            ).scalar_one()
        return Decimal(total)

    def _insert(self, record: CallRecord) -> None:
        with self._scope() as session:
            session.add(LlmCall(**record.model_dump()))
            session.flush()
