"""Follow-up rows, details and edits (05 §2, screens 51-52).

The list answers in two queries however many rows it returns. `overdue` is decided here, from
the UTC date, so the filter and the flag on each row can never disagree.
"""

import datetime as dt
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from pydantic import Field
from sqlalchemy import ColumnElement, and_, false, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.api.schemas.common import ApiModel, Evidence, ProjectRef
from covlens.api.schemas.findings import Hypothesis
from covlens.api.schemas.follow_ups import (
    FollowUpDetail,
    FollowUpFinding,
    FollowUpLogEntry,
    FollowUpPatch,
    FollowUpRow,
)
from covlens.db.models.accounts import Project, User
from covlens.db.models.records import AuditEvent
from covlens.db.models.review import FollowUp, Publication
from covlens.db.models.runs import Run
from covlens.domain.types import FollowUpSource, FollowUpStatus


def today_utc() -> dt.date:
    return dt.datetime.now(dt.UTC).date()


def _overdue(today: dt.date) -> ColumnElement[bool]:
    return and_(FollowUp.status == FollowUpStatus.OPEN.value, FollowUp.due_date < today)


class FollowUpSnapshot(ApiModel):
    """The basis frozen when the report was published; shown unchanged on screen 52."""

    findings: list[FollowUpFinding] = Field(default_factory=list)
    cause_status: str | None = None
    cause_note: str | None = None
    hypotheses: list[Hypothesis] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    review_comment: str | None = None


@dataclass(frozen=True)
class NewFollowUp:
    title: str
    source: FollowUpSource = FollowUpSource.MANUAL
    owner: str | None = None
    due_date: dt.date | None = None
    finding_id: UUID | None = None
    # A hand-written or edited item no longer points at findings (screen 52).
    linked: bool = False


async def create_follow_ups(
    db: AsyncSession,
    publication: Publication,
    items: list[NewFollowUp],
    snapshot: FollowUpSnapshot,
) -> list[FollowUp]:
    """Add one open row per item, sharing the publish-time snapshot. The caller commits."""
    frozen = snapshot.model_dump(mode="json")
    rows = [
        FollowUp(
            run_id=publication.run_id,
            publication_id=publication.id,
            finding_id=item.finding_id,
            title=item.title,
            owner=item.owner,
            due_date=item.due_date,
            status=FollowUpStatus.OPEN.value,
            source=item.source.value,
            linked=item.linked,
            snapshot=frozen,
            log=[],
        )
        for item in items
    ]
    db.add_all(rows)
    await db.flush()
    return rows


def _row(fu: FollowUp, version: int, run: Run, project: Project, today: dt.date) -> dict[str, Any]:
    status = FollowUpStatus(fu.status)
    return {
        "id": fu.id,
        "project": ProjectRef(id=str(project.id), code=project.code, name=project.name),
        "run_id": run.id,
        "run_no": run.run_no,
        # The calendar behind a period label is stored nowhere yet (see run_view).
        # Required string in the contract; empty until the calendar exists, so the screen
        # cannot mistake a guess for a label.
        "period_label": "",
        "report_version": version,
        "title": fu.title,
        "owner": fu.owner,
        "due_date": fu.due_date,
        "status": status,
        "overdue": status is FollowUpStatus.OPEN
        and fu.due_date is not None
        and fu.due_date < today,
        "closed_at": fu.closed_at,
    }


async def list_follow_ups(
    db: AsyncSession,
    *,
    status: FollowUpStatus | None,
    overdue: bool | None,
    project_id: UUID | None,
    limit: int,
    offset: int,
) -> tuple[list[FollowUpRow], int]:
    today = today_utc()
    where: list[ColumnElement[bool]] = []
    if status is not None:
        where.append(FollowUp.status == status.value)
    if overdue is True:
        where.append(_overdue(today))
    elif overdue is False:
        where.append(func.coalesce(_overdue(today), false()).is_(false()))
    if project_id is not None:
        where.append(Run.project_id == project_id)
    base = (
        select(FollowUp, Publication.version, Run, Project)
        .join(Publication, Publication.id == FollowUp.publication_id)
        .join(Run, Run.id == FollowUp.run_id)
        .join(Project, Project.id == Run.project_id)
        .where(*where)
    )
    total = await db.scalar(
        select(func.count()).select_from(base.with_only_columns(FollowUp.id).subquery())
    )
    rows = (
        await db.execute(
            base.order_by(
                FollowUp.status.desc(),  # "open" sorts before "done"
                FollowUp.due_date.asc().nulls_last(),
                FollowUp.created_at.desc(),
                FollowUp.id,
            )
            .limit(limit)
            .offset(offset)
        )
    ).all()
    items = [FollowUpRow(**_row(fu, v, run, project, today)) for fu, v, run, project in rows]
    return items, total or 0


async def follow_up_detail(
    db: AsyncSession, fuid: UUID, *, lock: bool = False
) -> FollowUpDetail | None:
    query = (
        select(FollowUp, Publication, Run, Project)
        .join(Publication, Publication.id == FollowUp.publication_id)
        .join(Run, Run.id == FollowUp.run_id)
        .join(Project, Project.id == Run.project_id)
        .where(FollowUp.id == fuid)
    )
    if lock:
        query = query.with_for_update(of=FollowUp)
    found = (await db.execute(query)).one_or_none()
    if found is None:
        return None
    fu, publication, run, project = found
    return _detail(fu, publication, run, project)


def _detail(fu: FollowUp, publication: Publication, run: Run, project: Project) -> FollowUpDetail:
    snapshot = FollowUpSnapshot.model_validate(fu.snapshot or {})
    return FollowUpDetail(
        **_row(fu, publication.version, run, project, today_utc()),
        publication_id=publication.id,
        published_at=publication.published_at,
        source=FollowUpSource(fu.source),
        linked=fu.linked,
        **snapshot.model_dump(),
        log=[FollowUpLogEntry(at=e["at"], actor=e["actor"], text=e["text"]) for e in fu.log],
    )


def _entry(at: dt.datetime, actor: str, kind: str, text: str) -> dict[str, str]:
    # `kind` is kept so a screen can restyle entries later; the contract exposes `text` only.
    return {"at": at.isoformat(), "actor": actor, "kind": kind, "text": text}


def _change(field: str, old: object, new: object) -> str:
    return f"{field}: {old if old is not None else '-'} -> {new if new is not None else '-'}"


async def apply_patch(db: AsyncSession, fu: FollowUp, patch: FollowUpPatch, user: User) -> None:
    """Apply the fields the client sent; each real change adds one line to the log.

    Fields left out stay as they are; `owner`/`due_date` sent as null are cleared.
    """
    sent = patch.model_fields_set
    now = dt.datetime.now(dt.UTC)
    actor = user.display_name
    added: list[dict[str, str]] = []
    changed: list[str] = []

    if "owner" in sent and patch.owner != fu.owner:
        added.append(_entry(now, actor, "owner", _change("owner", fu.owner, patch.owner)))
        fu.owner = patch.owner
        changed.append("owner")
    if "due_date" in sent and patch.due_date != fu.due_date:
        old = fu.due_date.isoformat() if fu.due_date else None
        new = patch.due_date.isoformat() if patch.due_date else None
        added.append(_entry(now, actor, "due_date", _change("due_date", old, new)))
        fu.due_date = patch.due_date
        changed.append("due_date")

    closing = patch.status is FollowUpStatus.DONE and fu.status != FollowUpStatus.DONE.value
    reopening = patch.status is FollowUpStatus.OPEN and fu.status != FollowUpStatus.OPEN.value
    if closing:
        # The closing note is the one line that records the outcome.
        added.append(_entry(now, actor, "closed", patch.note or ""))
        fu.status, fu.closed_at = FollowUpStatus.DONE.value, now
        changed.append("status")
    elif reopening:
        added.append(_entry(now, actor, "reopened", patch.note or "reopened"))
        fu.status, fu.closed_at = FollowUpStatus.OPEN.value, None
        changed.append("status")
    elif patch.note:
        added.append(_entry(now, actor, "note", patch.note))
        changed.append("note")

    if added:
        fu.log = [*fu.log, *added]
        db.add(
            AuditEvent(
                run_id=fu.run_id,
                actor=str(user.id),
                event="follow_up.updated",
                target=str(fu.id),
                data={"fields": changed},
            )
        )
