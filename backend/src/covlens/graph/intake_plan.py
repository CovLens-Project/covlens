"""What intake would fix for a project and reference date (03 §4.1).

`plan_intake` only reads. The `intake` node writes the plan as an input set; the intake
preview API calls the same function, so the screen and the run cannot disagree.
"""

import uuid
from collections.abc import Sequence
from datetime import date

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models import Document, DocumentVersion, Project, ReviewDecision, ReviewRequest
from covlens.domain.config import load_project
from covlens.domain.types import DecisionAction, ReviewRequestKind
from covlens.domain.versions import (
    ExclusionReason,
    VersionCandidate,
    apply_version_choices,
    select_versions,
)


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class PlannedInput(_Frozen):
    document_id: uuid.UUID
    document_version_id: uuid.UUID
    role: str
    sha256: str
    s3_key: str


class PlannedExclusion(_Frozen):
    document_version_id: uuid.UUID
    reason: ExclusionReason


class PlannedConflict(_Frozen):
    document_id: uuid.UUID
    role: str
    version_ids: list[uuid.UUID]


class IntakePlan(_Frozen):
    inputs: list[PlannedInput]  # selected and undated versions
    exclusions: list[PlannedExclusion]
    conflicts: list[PlannedConflict]
    missing: dict[str, list[str]]  # check item -> sorted role codes with no usable version

    @property
    def missing_roles(self) -> list[str]:
        return sorted({role for roles in self.missing.values() for role in roles})


async def chosen_versions(session: AsyncSession, run_id: uuid.UUID) -> dict[str, str]:
    """Versions a reviewer picked for conflicting documents of this run (03 §2.3): document
    key -> version key. The newest decision of a document wins."""
    rows = await session.execute(
        select(ReviewRequest.target_id, ReviewDecision.payload)
        .join(ReviewDecision, ReviewDecision.request_id == ReviewRequest.id)
        .where(
            ReviewRequest.run_id == run_id,
            ReviewRequest.kind == ReviewRequestKind.VERSION_CONFLICT.value,
            ReviewDecision.action == DecisionAction.APPROVE.value,
        )
        .order_by(ReviewDecision.created_at)
    )
    return {
        str(target): str(payload["document_version_id"])
        for target, payload in rows
        if target is not None and payload and payload.get("document_version_id")
    }


async def plan_intake(
    session: AsyncSession,
    project_id: uuid.UUID,
    reference_date: date,
    check_items: Sequence[str] | None = None,
    *,
    run_id: uuid.UUID | None = None,
) -> IntakePlan:
    """`run_id` lets a run's earlier version-conflict decisions apply; a preview passes none."""
    # Two queries whatever the number of documents: the project, then all its versions.
    project = (await session.execute(select(Project).where(Project.id == project_id))).scalar_one()
    required = load_project(project.config_key).required_inputs
    items = list(check_items) if check_items else sorted(required)
    unknown = [item for item in items if item not in required]
    if unknown:
        raise ValueError(f"unknown check items for project {project.code}: {unknown}")

    rows = (
        await session.execute(
            select(DocumentVersion, Document.role)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(Document.project_id == project_id)
            .order_by(DocumentVersion.valid_from.nulls_first(), DocumentVersion.id)
        )
    ).all()
    versions = {str(v.id): v for v, _ in rows}
    candidates = [
        VersionCandidate(
            document_key=str(v.document_id),
            version_key=str(v.id),
            role=role,
            valid_from=v.valid_from,
            valid_to=v.valid_to,
        )
        for v, role in rows
    ]
    selection = select_versions(candidates, reference_date)
    if run_id is not None:
        selection = apply_version_choices(selection, await chosen_versions(session, run_id))

    used = [versions[key] for key in (*selection.selected, *selection.undated)]
    roles_by_version = {str(v.id): role for v, role in rows}
    inputs = [
        PlannedInput(
            document_id=v.document_id,
            document_version_id=v.id,
            role=roles_by_version[str(v.id)],
            sha256=v.sha256,
            s3_key=v.s3_key,
        )
        for v in used
    ]
    conflicts = [
        PlannedConflict(
            document_id=uuid.UUID(c.document_key),
            role=c.role,
            version_ids=[uuid.UUID(k) for k in c.version_keys],
        )
        for c in selection.conflicts
    ]
    # A conflicted document's role is not "missing": the conflict warning speaks for it.
    present = {i.role for i in inputs} | {c.role for c in conflicts}
    missing = {
        item: sorted(role.value for role in required[item] if role.value not in present)
        for item in items
    }
    return IntakePlan(
        inputs=inputs,
        exclusions=[
            PlannedExclusion(document_version_id=uuid.UUID(e.version_key), reason=e.reason)
            for e in selection.excluded
        ],
        conflicts=conflicts,
        missing=missing,
    )
