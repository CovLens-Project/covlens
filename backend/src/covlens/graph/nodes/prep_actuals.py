"""Prep branch `actuals` (03 §4.4): series, outages, outage documents, contract COD, market."""

import datetime as dt
import logging
import uuid
from typing import Any

from covlens.db.models import DocumentVersion, Project
from covlens.domain.config import load_project
from covlens.graph.deps import NodeDeps, get_deps, get_sessions
from covlens.graph.prep_inputs import ACTUALS_ROLE, SIGNED_TERMS_ROLE, run_input_versions
from covlens.graph.prep_nodes import PrepTally, isolated
from covlens.graph.state import RunState
from covlens.ingest.actuals_pipeline import prep_actuals_version

logger = logging.getLogger("covlens.graph")

NODE = "prep_actuals"
PREP_KEY = "actuals"


async def _market(
    tally: PrepTally,
    deps: NodeDeps,
    run_id: uuid.UUID,
    indicators: list[str],
    period: dict[str, Any],
) -> None:
    """Reference prices only: never a verdict input, so any problem is a warning (SR-16)."""
    if deps.market_fetcher is None:
        tally.warn("market_unavailable", "no market price source is configured")
        return
    # Both period days are included; the adapter owns the window arithmetic (B-08).
    start, end = dt.date.fromisoformat(period["start"]), dt.date.fromisoformat(period["end"])
    for indicator in indicators:
        try:
            await deps.market_fetcher(run_id, indicator, start, end)
        except Exception as exc:
            logger.warning(
                "market fetch failed", extra={"indicator": indicator, "error": type(exc).__name__}
            )
            tally.warn(
                "market_unavailable", f"{indicator} could not be fetched: {type(exc).__name__}"
            )


async def run(state: RunState) -> dict[str, Any]:
    sessions, deps = get_sessions(), get_deps()
    run_id = uuid.UUID(state["run_id"])
    async with sessions() as session:
        project = await session.get(Project, uuid.UUID(state["project_id"]))
        if project is None:
            raise LookupError(f"project {state['project_id']} not found")
        inputs = await run_input_versions(
            session, run_id, uuid.UUID(state["input_set_id"]), [SIGNED_TERMS_ROLE, ACTUALS_ROLE]
        )
        config_key = project.config_key

    tally = PrepTally(NODE)
    for role, version in inputs:

        async def one(role: str = role, version: DocumentVersion = version) -> None:
            async with sessions() as session, session.begin():
                row = await session.get(DocumentVersion, version.id)
                owner = await session.get(Project, uuid.UUID(state["project_id"]))
                if row is None or owner is None:
                    raise LookupError("document version or project vanished")
                result = await prep_actuals_version(session, deps, row, role, owner)
            if result.outcome == "work":
                tally.work += 1
            elif result.outcome == "reuse":
                tally.reuse += 1
            for code in result.warnings:
                tally.warn(code, "needs a person's link", document_version_id=str(version.id))

        await isolated(tally, version.id, one)

    indicators = load_project(config_key).market_indicators
    if indicators:
        await _market(tally, deps, run_id, list(indicators), state["period"])
    return tally.update(PREP_KEY)
