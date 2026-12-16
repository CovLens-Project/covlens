"""Prep branch `model` (03 §4.3): read the financial model and propose metric mappings."""

import uuid
from typing import Any

from covlens.db.models import DocumentVersion, Project
from covlens.graph.deps import get_deps, get_sessions
from covlens.graph.prep_inputs import MODEL_ROLE, run_input_versions
from covlens.graph.prep_nodes import PrepTally, isolated
from covlens.graph.state import RunState
from covlens.ingest.model_pipeline import map_model_version

NODE = "map_model"
PREP_KEY = "model"


async def run(state: RunState) -> dict[str, Any]:
    sessions, deps = get_sessions(), get_deps()
    run_id = uuid.UUID(state["run_id"])
    async with sessions() as session:
        inputs = await run_input_versions(
            session, run_id, uuid.UUID(state["input_set_id"]), [MODEL_ROLE]
        )

    tally = PrepTally(NODE)
    for _, version in inputs:

        async def one(version: DocumentVersion = version) -> None:
            async with sessions() as session, session.begin():
                row = await session.get(DocumentVersion, version.id)
                project = await session.get(Project, uuid.UUID(state["project_id"]))
                if row is None or project is None:
                    raise LookupError("document version or project vanished")
                result = await map_model_version(session, deps, row, project, run_id=run_id)
            if result.outcome == "work":
                tally.work += 1
            else:
                tally.reuse += 1
            for w in result.warnings:
                tally.warn(w.code, w.detail or w.code, document_version_id=str(version.id))

        await isolated(tally, version.id, one)
    return tally.update(PREP_KEY)
