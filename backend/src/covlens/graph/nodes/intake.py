"""01 intake: fix the input set for this pass (03 §4.1, 04 `run_inputs`).

The DB session comes from the runner through `config["configurable"]["session_factory"]`,
read with `get_config()`, so the other node signatures stay `(state) -> update`.
"""

import uuid
from typing import Any

from langgraph.config import get_config
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.db.models import Run, RunInput, RunInputExclusion
from covlens.domain.types import ReviewRequestKind
from covlens.domain.versions import (
    ExcludedVersion,
    VersionCandidate,
    VersionConflict,
    VersionSelection,
    select_versions,
)
from covlens.graph.deps import SESSION_FACTORY_KEY
from covlens.graph.intake_plan import IntakePlan, plan_intake
from covlens.graph.state import RunState

__all__ = [
    "ExcludedVersion",
    "IntakePlan",
    "VersionCandidate",
    "VersionConflict",
    "VersionSelection",
    "plan_intake",
    "record_input_set",
    "run",
    "select_versions",
]


async def record_input_set(
    session: AsyncSession,
    *,
    run_id: uuid.UUID,
    input_set_id: uuid.UUID,
    previous_input_set_id: uuid.UUID | None,
    plan: IntakePlan,
) -> None:
    """Write the plan as one input set. Rows of the same (run, input set) are replaced, so
    running it twice leaves no duplicates (03 §1)."""
    for model in (RunInput, RunInputExclusion):
        await session.execute(
            delete(model).where(model.run_id == run_id, model.input_set_id == input_set_id)
        )
    session.add_all(
        RunInput(
            run_id=run_id,
            input_set_id=input_set_id,
            previous_input_set_id=previous_input_set_id,
            role=i.role,
            document_version_id=i.document_version_id,
            sha256=i.sha256,
            s3_key=i.s3_key,
        )
        for i in plan.inputs
    )
    session.add_all(
        RunInputExclusion(
            run_id=run_id,
            input_set_id=input_set_id,
            document_version_id=e.document_version_id,
            reason=e.reason,
        )
        for e in plan.exclusions
    )
    await session.execute(update(Run).where(Run.id == run_id).values(missing=plan.missing_roles))


def _warnings(plan: IntakePlan) -> list[dict[str, Any]]:
    return [
        {
            "source": "intake",
            "code": ReviewRequestKind.VERSION_CONFLICT.value,
            "message": "more than one version is valid on the reference date",
            "document_id": str(c.document_id),
            "version_ids": [str(v) for v in c.version_ids],
        }
        for c in plan.conflicts
    ]


async def run(state: RunState) -> dict[str, Any]:
    sessions: async_sessionmaker[AsyncSession] = get_config()["configurable"][SESSION_FACTORY_KEY]
    run_id = uuid.UUID(state["run_id"])
    input_set_id = uuid.uuid4()
    async with sessions() as session, session.begin():
        run_row = (await session.execute(select(Run).where(Run.id == run_id))).scalar_one()
        # The pass before this one (a supplement re-entry) is whatever the run points at;
        # the state's own input_set_id is a placeholder on the first pass.
        previous = run_row.current_input_set_id
        plan = await plan_intake(session, run_row.project_id, run_row.reference_date, run_id=run_id)
        await record_input_set(
            session,
            run_id=run_id,
            input_set_id=input_set_id,
            previous_input_set_id=previous,
            plan=plan,
        )
    return {
        "input_set_id": str(input_set_id),
        "missing": plan.missing_roles,
        "warnings": _warnings(plan),
    }
