"""04 §2.6 review, checklist and deliverables."""

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import CheckConstraint, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from covlens.db.base import Base, IdMixin, fk, flag, in_check, jsonb, values_of
from covlens.domain.types import DecisionAction, FollowUpSource, FollowUpStatus

REVIEW_REQUEST_KINDS = ("rule", "mapping", "interpretation", "version_conflict", "missing_type")
CHECKLIST_STATUSES = ("unchecked", "agreed", "disagreed")

# `review_requests.status`, written by resolve_rules and human_review. Plain constants, not an
# API enum: no endpoint returns them yet.
REQUEST_PENDING = "pending"
REQUEST_APPROVED = "approved"
REQUEST_REVISED = "revised"
REQUEST_REJECTED = "rejected"


class ReviewRequest(IdMixin, Base):
    __tablename__ = "review_requests"
    __table_args__ = (in_check("kind", REVIEW_REQUEST_KINDS),)

    run_id: Mapped[uuid.UUID] = fk("runs", index=True)
    input_set_id: Mapped[uuid.UUID]
    kind: Mapped[str]
    target_id: Mapped[uuid.UUID | None]
    why: Mapped[str]
    options: Mapped[Any | None] = jsonb(nullable=True)
    impact: Mapped[Any | None] = jsonb(nullable=True)
    status: Mapped[str]


class ReviewDecision(IdMixin, Base):
    __tablename__ = "review_decisions"
    # SR-33: empty or whitespace-only reasons are rejected by the DB as well.
    __table_args__ = (
        in_check("action", values_of(DecisionAction)),
        CheckConstraint("length(btrim(reason, E' \\t\\r\\n')) > 0", name="reason_not_blank"),
    )

    request_id: Mapped[uuid.UUID | None] = fk("review_requests", nullable=True, index=True)
    run_id: Mapped[uuid.UUID] = fk("runs", index=True)
    reviewer_id: Mapped[uuid.UUID] = fk("users")
    action: Mapped[str]
    reason: Mapped[str]
    payload: Mapped[Any | None] = jsonb(nullable=True)


class ChecklistItem(IdMixin, Base):
    __tablename__ = "checklist_items"
    __table_args__ = (in_check("status", CHECKLIST_STATUSES),)

    run_id: Mapped[uuid.UUID] = fk("runs", index=True)
    input_set_id: Mapped[uuid.UUID]
    finding_id: Mapped[uuid.UUID] = fk("findings")
    status: Mapped[str] = mapped_column(server_default="unchecked")
    note: Mapped[str]
    checked_by: Mapped[uuid.UUID | None] = fk("users", nullable=True)


class ReportDraft(IdMixin, Base):
    __tablename__ = "report_drafts"

    run_id: Mapped[uuid.UUID] = fk("runs", index=True)
    input_set_id: Mapped[uuid.UUID]
    version: Mapped[int]
    sections: Mapped[Any] = jsonb()
    validation: Mapped[Any | None] = jsonb(nullable=True)
    edited_by: Mapped[uuid.UUID | None] = fk("users", nullable=True)


class WatchlistProposal(IdMixin, Base):
    __tablename__ = "watchlist_proposals"

    run_id: Mapped[uuid.UUID] = fk("runs", index=True)
    finding_id: Mapped[uuid.UUID] = fk("findings")
    reason: Mapped[str]
    recheck_date: Mapped[dt.date | None]


class Publication(IdMixin, Base):
    __tablename__ = "publications"
    __table_args__ = (UniqueConstraint("run_id", "version"),)

    run_id: Mapped[uuid.UUID] = fk("runs")
    version: Mapped[int]
    report_draft_id: Mapped[uuid.UUID] = fk("report_drafts")
    published_by: Mapped[str]
    s3_key: Mapped[str]
    published_at: Mapped[dt.datetime]


class FollowUp(IdMixin, Base):
    __tablename__ = "follow_ups"
    __table_args__ = (
        in_check("source", values_of(FollowUpSource)),
        in_check("status", values_of(FollowUpStatus)),
    )

    run_id: Mapped[uuid.UUID] = fk("runs", index=True)
    publication_id: Mapped[uuid.UUID] = fk("publications", index=True)
    finding_id: Mapped[uuid.UUID | None] = fk("findings", nullable=True)
    title: Mapped[str]
    owner: Mapped[str | None]
    due_date: Mapped[dt.date | None]
    status: Mapped[str]
    source: Mapped[str] = mapped_column(server_default="manual")
    # False once the reviewer rewrote a cause proposal (screen 52).
    linked: Mapped[bool] = flag()
    # Basis frozen at publish time so later runs cannot move it (screen 52).
    snapshot: Mapped[Any | None] = jsonb(nullable=True)
    log: Mapped[Any] = mapped_column(JSONB, server_default=text("'[]'::jsonb"), nullable=False)
    closed_at: Mapped[dt.datetime | None]
