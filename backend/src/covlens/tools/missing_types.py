"""Long-term memory of confirmed missing clause types (D-43 (4), 03 §4.5).

A reviewer confirms "these documents have no such clause". The confirmation holds for the same
contract and licence versions only: a new version of either asks again. The caller commits.
"""

import datetime as dt
import hashlib
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models import MissingTypeApproval, RunInput
from covlens.domain.types import DocumentRole

# The documents a clause type is looked for in; notices and approvals change every run.
SET_ROLES = (DocumentRole.CONTRACT.value, DocumentRole.LICENSE.value)


async def document_set_hash(
    session: AsyncSession, run_id: uuid.UUID, input_set_id: uuid.UUID
) -> str:
    ids = await session.scalars(
        select(RunInput.document_version_id).where(
            RunInput.run_id == run_id,
            RunInput.input_set_id == input_set_id,
            RunInput.role.in_(SET_ROLES),
        )
    )
    joined = "\n".join(sorted({str(i) for i in ids}))
    return hashlib.sha256(joined.encode()).hexdigest()


async def confirmed_types(session: AsyncSession, project_id: uuid.UUID, set_hash: str) -> set[str]:
    rows = await session.scalars(
        select(MissingTypeApproval.clause_type).where(
            MissingTypeApproval.project_id == project_id,
            MissingTypeApproval.document_set_hash == set_hash,
            MissingTypeApproval.revoked_reason.is_(None),
        )
    )
    return set(rows)


async def confirm(
    session: AsyncSession,
    *,
    project_id: uuid.UUID,
    clause_type: str,
    set_hash: str,
    reviewer_id: uuid.UUID,
    run_id: uuid.UUID,
    approved_at: dt.datetime,
) -> bool:
    """Store the confirmation once. Returns False when it was already there."""
    if clause_type in await confirmed_types(session, project_id, set_hash):
        return False
    session.add(
        MissingTypeApproval(
            project_id=project_id,
            clause_type=clause_type,
            document_set_hash=set_hash,
            approved_by=reviewer_id,
            run_id=run_id,
            approved_at=approved_at,
        )
    )
    await session.flush()
    return True
