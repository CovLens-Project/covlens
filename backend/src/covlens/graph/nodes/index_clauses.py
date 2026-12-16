"""Prep branch `clauses` (03 §4.2): split, link, embed, label and translate each document."""

import uuid
from typing import Any

from sqlalchemy import update

from covlens.db.models import DocumentVersion, Project
from covlens.graph.deps import get_deps, get_sessions
from covlens.graph.prep_inputs import TEXT_ROLES, is_text_source, run_input_versions
from covlens.graph.prep_nodes import PrepTally, isolated
from covlens.graph.state import RunState
from covlens.ingest.pipeline import index_version

NODE = "index_clauses"
PREP_KEY = "clauses"


async def run(state: RunState) -> dict[str, Any]:
    sessions, deps = get_sessions(), get_deps()
    run_id = uuid.UUID(state["run_id"])
    async with sessions() as session:
        project = await session.get(Project, uuid.UUID(state["project_id"]))
        if project is None:
            raise LookupError(f"project {state['project_id']} not found")
        inputs = await run_input_versions(
            session, run_id, uuid.UUID(state["input_set_id"]), TEXT_ROLES
        )
    # Other formats (an xlsx regulatory model) are not text sources.
    targets = [(role, v) for role, v in inputs if is_text_source(role, v.mime)]

    tally = PrepTally(NODE)
    clauses = 0
    for role, version in targets:

        async def one(role: str = role, version: DocumentVersion = version) -> None:
            nonlocal clauses
            # One transaction per document: a failure rolls back only that document.
            async with sessions() as session, session.begin():
                row = await session.get(DocumentVersion, version.id)
                owner = await session.get(Project, project.id)
                if row is None or owner is None:
                    raise LookupError("document version vanished")
                result = await index_version(session, deps, row, role, owner, run_id=run_id)
            clauses += result.clause_count
            if result.outcome == "work":
                tally.work += 1
            else:
                tally.reuse += 1
            for code in result.warnings:
                tally.warn(
                    code,
                    "check the source document",
                    document_version_id=str(version.id),
                )

        if not await isolated(tally, version.id, one):
            async with sessions() as session, session.begin():
                await session.execute(
                    update(DocumentVersion)
                    .where(DocumentVersion.id == version.id)
                    .values(ingest_status="failed")
                )
    return tally.update(PREP_KEY, clauses=clauses)
