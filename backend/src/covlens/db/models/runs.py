"""04 §2.3 runs, inputs, steps, jobs, market snapshots."""

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import CheckConstraint, Index, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from covlens.db.base import Base, IdMixin, fk, flag, in_check, jsonb, text_array, values_of
from covlens.domain.types import JobKind, RunMode, RunStatus, StepStatus

JOB_STATUSES = ("queued", "running", "done", "failed")
EXCLUSION_REASONS = ("not_valid_on_reference_date", "mock_in_public_run", "superseded")
MARKET_PROVIDERS = ("elexon",)
# SR-02: at most one active run per project, mode and period.
ACTIVE_RUN_STATUSES = (
    RunStatus.QUEUED,
    RunStatus.RUNNING,
    RunStatus.WAITING_REVIEW,
    RunStatus.WAITING_SUPPLEMENT,
    RunStatus.WAITING_PUBLISH,
)
_ACTIVE_PREDICATE = "status IN (" + ", ".join(f"'{s.value}'" for s in ACTIVE_RUN_STATUSES) + ")"


class Run(IdMixin, Base):
    __tablename__ = "runs"
    __table_args__ = (
        in_check("mode", values_of(RunMode)),
        in_check("status", values_of(RunStatus)),
        Index(
            "uq_runs_active_project_mode_period",
            "project_id",
            "mode",
            "period_start",
            "period_end",
            unique=True,
            postgresql_where=text(_ACTIVE_PREDICATE),
        ),
    )

    project_id: Mapped[uuid.UUID] = fk("projects", index=True)
    run_no: Mapped[str]
    mode: Mapped[str]
    apply_mock_defaults: Mapped[bool] = flag()
    period_start: Mapped[dt.date]
    period_end: Mapped[dt.date]
    tz: Mapped[str]
    reference_date: Mapped[dt.date]
    status: Mapped[str]
    current_node: Mapped[str | None]
    current_input_set_id: Mapped[uuid.UUID | None]
    missing: Mapped[list[str]] = text_array()
    requested_by: Mapped[uuid.UUID] = fk("users")
    parent_run_id: Mapped[uuid.UUID | None] = fk("runs", nullable=True)


class RunInput(IdMixin, Base):
    __tablename__ = "run_inputs"

    run_id: Mapped[uuid.UUID] = fk("runs", index=True)
    input_set_id: Mapped[uuid.UUID]
    previous_input_set_id: Mapped[uuid.UUID | None]
    role: Mapped[str]
    document_version_id: Mapped[uuid.UUID] = fk("document_versions")
    sha256: Mapped[str]
    s3_key: Mapped[str]


class RunInputExclusion(IdMixin, Base):
    __tablename__ = "run_input_exclusions"
    __table_args__ = (in_check("reason", EXCLUSION_REASONS),)

    run_id: Mapped[uuid.UUID] = fk("runs", index=True)
    input_set_id: Mapped[uuid.UUID]
    document_version_id: Mapped[uuid.UUID] = fk("document_versions")
    reason: Mapped[str]


class RunStep(IdMixin, Base):
    __tablename__ = "run_steps"
    # Idempotency key (03 §1): re-running a node in the same input set overwrites.
    __table_args__ = (
        UniqueConstraint("run_id", "input_set_id", "node"),
        in_check("status", values_of(StepStatus)),
        CheckConstraint("stage BETWEEN 1 AND 3", name="stage_valid"),
    )

    run_id: Mapped[uuid.UUID] = fk("runs")
    input_set_id: Mapped[uuid.UUID]
    node: Mapped[str]
    stage: Mapped[int]
    status: Mapped[str]
    started_at: Mapped[dt.datetime | None]
    ended_at: Mapped[dt.datetime | None]
    summary: Mapped[Any | None] = jsonb(nullable=True)


class Job(IdMixin, Base):
    __tablename__ = "jobs"
    __table_args__ = (
        in_check("kind", values_of(JobKind)),
        in_check("status", JOB_STATUSES),
        Index("ix_jobs_status_created_at", "status", "created_at"),
    )

    kind: Mapped[str]
    run_id: Mapped[uuid.UUID | None] = fk("runs", nullable=True)
    payload: Mapped[Any] = jsonb()
    status: Mapped[str] = mapped_column(server_default="queued")
    attempts: Mapped[int] = mapped_column(server_default="0")
    locked_at: Mapped[dt.datetime | None]
    last_error: Mapped[str | None]


class MarketSnapshot(IdMixin, Base):
    __tablename__ = "market_snapshots"
    __table_args__ = (in_check("provider", MARKET_PROVIDERS),)

    run_id: Mapped[uuid.UUID] = fk("runs", index=True)
    provider: Mapped[str]
    indicator: Mapped[str]
    period_start: Mapped[dt.datetime]
    period_end: Mapped[dt.datetime]
    s3_key: Mapped[str]
    summary: Mapped[Any] = jsonb()
    fetched_at: Mapped[dt.datetime]
    attribution: Mapped[str]
