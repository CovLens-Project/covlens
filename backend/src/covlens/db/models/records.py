"""04 §2.7 LLM call log and audit events."""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Mapped, mapped_column

from covlens.db.base import Base, IdMixin, fk, jsonb, text_array


class LlmCall(IdMixin, Base):
    __tablename__ = "llm_calls"

    # run_id is NULL for calls outside a run (e.g. ingest-time translation, D-22).
    run_id: Mapped[uuid.UUID | None] = fk("runs", nullable=True, index=True)
    node: Mapped[str | None]
    task: Mapped[str]
    requested_model: Mapped[str]
    model: Mapped[str | None]
    prompt_version: Mapped[str]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    cache_read_tokens: Mapped[int | None]
    cache_write_tokens: Mapped[int | None]
    latency_ms: Mapped[int | None]
    stop_reason: Mapped[str | None]
    outcome: Mapped[str]
    cost_usd: Mapped[Decimal | None]
    evidence_ids: Mapped[list[str] | None] = text_array(nullable=True)


class AuditEvent(IdMixin, Base):
    __tablename__ = "audit_events"

    run_id: Mapped[uuid.UUID | None] = fk("runs", nullable=True, index=True)
    actor: Mapped[str]
    event: Mapped[str]
    target: Mapped[str | None]
    data: Mapped[Any | None] = jsonb(nullable=True)
    at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
