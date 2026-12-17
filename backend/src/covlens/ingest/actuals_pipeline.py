"""Per-version handling of actuals and signed terms for `prep_actuals` (03 §4.4).

The actual COD comes from the commercial-operation row of a milestone table (`milestone`
column). A commissioning certificate (PDF) is evidence only and is not read; without a milestone
table the value is structured input or a value a person transcribed (B-07).
"""

import logging
from typing import Any, Literal

import anyio.to_thread
from pydantic import BaseModel
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models import ActualSeries, DocumentVersion, OutageEvent, Project
from covlens.ingest.actuals import (
    METRIC_CONTRACT_COD,
    ActualsError,
    SourceMeta,
    match_outage_documents,
    read_milestones_cod,
    read_outage_csv,
    read_series_csv,
    read_signed_terms,
    save_actual_cod,
    save_contract_cod,
    save_outages,
    save_series,
)
from covlens.ingest.pipeline import PipelineDeps

logger = logging.getLogger(__name__)

ACTUALS_ROLE = "actuals"
SIGNED_TERMS_ROLE = "signed_terms"


class ActualsVersionResult(BaseModel):
    outcome: Literal["work", "reuse", "skip"]
    warnings: list[str] = []  # codes only


async def _count(session: AsyncSession, query: Select[Any]) -> int:
    return int(await session.scalar(query) or 0)


def _is_outage_log(data: bytes) -> bool:
    header = data.split(b"\n", 1)[0].decode("utf-8", errors="replace").lower()
    return "outage_id" in [c.strip() for c in header.split(",")]


def _is_milestone_table(data: bytes) -> bool:
    header = data.split(b"\n", 1)[0].decode("utf-8", errors="replace").lower()
    return "milestone" in [c.strip() for c in header.split(",")]


async def prep_actuals_version(
    session: AsyncSession,
    deps: PipelineDeps,
    version: DocumentVersion,
    role: str,
    project: Project,
) -> ActualsVersionResult:
    version_id = version.id
    if role == SIGNED_TERMS_ROLE:
        found = await _count(
            session,
            select(func.count())
            .select_from(ActualSeries)
            .where(
                ActualSeries.document_version_id == version_id,
                ActualSeries.metric == METRIC_CONTRACT_COD,
            ),
        )
        if found:
            return ActualsVersionResult(outcome="reuse")
        data = await anyio.to_thread.run_sync(deps.need_storage().read_bytes, version.s3_key)
        terms = read_signed_terms(data)
        await session.run_sync(lambda s: save_contract_cod(s, version_id, terms))
        return ActualsVersionResult(outcome="work")

    if role != ACTUALS_ROLE or not version.s3_key.lower().endswith(".csv"):
        # A commissioning certificate (PDF) shares the role; it is evidence, not a table.
        return ActualsVersionResult(outcome="skip")

    stored = await _count(
        session,
        select(func.count())
        .select_from(ActualSeries)
        .where(ActualSeries.document_version_id == version_id),
    ) + await _count(
        session,
        select(func.count())
        .select_from(OutageEvent)
        .where(OutageEvent.document_version_id == version_id),
    )
    outcome: Literal["work", "reuse"] = "reuse"
    if not stored:
        data = await anyio.to_thread.run_sync(deps.need_storage().read_bytes, version.s3_key)
        # Naive timestamps are read in the project's zone when it has one; without it they
        # are an error rather than a guess (03 §4.4).
        meta = SourceMeta(source_tz=project.timezone)
        if _is_milestone_table(data):
            milestone = read_milestones_cod(data)
            if milestone.actual_date is None:
                # Nothing stored, so a re-run reads the file again and warns again.
                return ActualsVersionResult(outcome="work", warnings=["actual_cod_missing"])
            evidence = f"doc:{version_id}:row{milestone.source_row}"
            cod = milestone.actual_date
            await session.run_sync(lambda s: save_actual_cod(s, version_id, cod, evidence))
        elif _is_outage_log(data):
            outages = read_outage_csv(data, meta)
            await session.run_sync(lambda s: save_outages(s, version_id, outages))
        else:
            points = read_series_csv(data, meta)
            await session.run_sync(lambda s: save_series(s, version_id, points))
        outcome = "work"

    warnings: list[str] = []
    has_outages = await _count(
        session,
        select(func.count())
        .select_from(OutageEvent)
        .where(OutageEvent.document_version_id == version_id),
    )
    if has_outages:
        project_id = project.id
        try:
            await session.run_sync(lambda s: match_outage_documents(s, project_id, version_id))
        except ActualsError:
            # Two documents for one outage need a person's link (B-07); until then no
            # document is attached, so no deduction is allowed (conservative).
            warnings.append("outage_match_ambiguous")
    return ActualsVersionResult(outcome=outcome, warnings=warnings)
