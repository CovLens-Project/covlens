"""`query_actuals(input_set_id, metric, period) -> ActualValue` (03 §5, B-07).

Reads only versions pinned in the input set. A missing value is reported as `missing=True`
with no number, so compare can turn it into MISSING_INPUT instead of guessing.
"""

import datetime as dt
import uuid
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from covlens.db.models.documents import ActualSeries, OutageEvent
from covlens.db.models.runs import RunInput
from covlens.domain.formulas.vl import OutageInput
from covlens.domain.types import DocumentRole
from covlens.ingest.actuals import (
    METRIC_ACTUAL_COD,
    METRIC_CONTRACT_COD,
    UNIT_DATE,
    UNIT_MWH,
    is_deductible,
)

METRIC_TOTAL_OUTAGE = "total_outage_mwh"
METRIC_DEDUCTED_OUTAGE = "deducted_outage_mwh"
_SUMMED_UNITS = {UNIT_MWH, "days"}
_INPUT_ROLES = (DocumentRole.ACTUALS.value, DocumentRole.SIGNED_TERMS.value)


class Period(BaseModel):
    """Inclusive UTC calendar days."""

    model_config = ConfigDict(frozen=True)

    start: dt.date
    end: dt.date

    @model_validator(mode="after")
    def _ordered(self) -> "Period":
        if self.end < self.start:
            raise ValueError("period end is before start")
        return self

    @property
    def start_ts(self) -> dt.datetime:
        return dt.datetime.combine(self.start, dt.time(), tzinfo=dt.UTC)

    @property
    def end_ts(self) -> dt.datetime:
        """Exclusive upper bound."""
        return dt.datetime.combine(self.end + dt.timedelta(days=1), dt.time(), tzinfo=dt.UTC)


class ActualValue(BaseModel):
    model_config = ConfigDict(frozen=True)

    metric: str
    value: Decimal | dt.date | None = None
    unit: str | None = None
    source_row_ids: list[uuid.UUID] = []  # actual_series.id or outage_events.id
    document_version_ids: list[uuid.UUID] = []
    missing: bool = False


class OutageSummary(BaseModel):
    """What the C-01 availability formula takes, plus the outages that lack approval."""

    model_config = ConfigDict(frozen=True)

    total_outage_mwh: Decimal
    deducted_outage_mwh: Decimal
    outages: list[OutageInput]
    unapproved_outage_ids: list[str]  # not deducted; includes notice-only outages
    notice_only_outage_ids: list[str]
    source_row_ids: list[uuid.UUID]
    document_version_ids: list[uuid.UUID]
    unknown_energy_outage_ids: list[str]  # energy missing: no number may be assumed


def _input_versions(
    session: Session, input_set_id: uuid.UUID, roles: tuple[str, ...]
) -> list[uuid.UUID]:
    ids = list(
        session.scalars(
            select(RunInput.document_version_id)
            .where(RunInput.input_set_id == input_set_id, RunInput.role.in_(roles))
            .distinct()
        )
    )
    if not ids:
        has_set = session.scalar(
            select(RunInput.id).where(RunInput.input_set_id == input_set_id).limit(1)
        )
        if has_set is None:
            raise LookupError(f"unknown input set {input_set_id}")
    return ids


def outage_summary(session: Session, input_set_id: uuid.UUID, period: Period) -> OutageSummary:
    """Outages whose start falls in the period (an event is never split across periods)."""
    versions = _input_versions(session, input_set_id, (DocumentRole.ACTUALS.value,))
    events = list(
        session.scalars(
            select(OutageEvent)
            .where(
                OutageEvent.document_version_id.in_(versions),
                OutageEvent.start_ts >= period.start_ts,
                OutageEvent.start_ts < period.end_ts,
            )
            .order_by(OutageEvent.start_ts, OutageEvent.outage_id)
        )
    )
    # The pairing is stored per project when the log is ingested; only a document this run
    # pinned may allow a deduction, so a version left out of the input set counts for nothing.
    pinned = set(
        session.scalars(
            select(RunInput.document_version_id).where(RunInput.input_set_id == input_set_id)
        )
    )

    def approved(e: OutageEvent) -> bool:
        return is_deductible(e) and e.approval_doc_version_id in pinned

    outages: list[OutageInput] = []
    unknown: list[str] = []
    for e in events:
        if e.energy_mwh is None:
            unknown.append(e.outage_id)
            continue
        outages.append(
            OutageInput(outage_id=e.outage_id, outage_mwh=e.energy_mwh, deducted=approved(e))
        )
    total = sum((o.outage_mwh for o in outages), Decimal(0))
    deducted = sum((o.outage_mwh for o in outages if o.deducted), Decimal(0))
    by_id = {e.outage_id: e for e in events}
    return OutageSummary(
        total_outage_mwh=total,
        deducted_outage_mwh=deducted,
        outages=outages,
        unapproved_outage_ids=[o.outage_id for o in outages if not o.deducted],
        notice_only_outage_ids=[
            o.outage_id
            for o in outages
            if not o.deducted and by_id[o.outage_id].notice_doc_version_id in pinned
        ],
        source_row_ids=[e.id for e in events],
        document_version_ids=sorted({e.document_version_id for e in events}),
        unknown_energy_outage_ids=unknown,
    )


def query_actuals(
    session: Session, input_set_id: uuid.UUID, metric: str, period: Period
) -> ActualValue:
    if metric in (METRIC_TOTAL_OUTAGE, METRIC_DEDUCTED_OUTAGE):
        summary = outage_summary(session, input_set_id, period)
        if not summary.source_row_ids or summary.unknown_energy_outage_ids:
            return ActualValue(metric=metric, unit=UNIT_MWH, missing=True,
                               source_row_ids=summary.source_row_ids,
                               document_version_ids=summary.document_version_ids)  # fmt: skip
        outage_value = (
            summary.total_outage_mwh
            if metric == METRIC_TOTAL_OUTAGE
            else summary.deducted_outage_mwh
        )
        return ActualValue(metric=metric, value=outage_value, unit=UNIT_MWH,
                           source_row_ids=summary.source_row_ids,
                           document_version_ids=summary.document_version_ids)  # fmt: skip

    versions = _input_versions(session, input_set_id, _INPUT_ROLES)
    query = select(ActualSeries).where(
        ActualSeries.document_version_id.in_(versions), ActualSeries.metric == metric
    )
    if metric not in (METRIC_CONTRACT_COD, METRIC_ACTUAL_COD):
        query = query.where(ActualSeries.ts >= period.start_ts, ActualSeries.ts < period.end_ts)
    rows = list(session.scalars(query.order_by(ActualSeries.ts, ActualSeries.id)))
    if not rows:
        return ActualValue(metric=metric, missing=True)

    ids = [r.id for r in rows]
    doc_ids = sorted({r.document_version_id for r in rows})
    unit = rows[0].unit
    if unit == UNIT_DATE:
        # Dates are singletons. Two different dates is a conflict, not something to pick from.
        days = {r.flags["date"] for r in rows if r.flags}
        if len(days) != 1:
            return ActualValue(metric=metric, unit=unit, missing=True,
                               source_row_ids=ids, document_version_ids=doc_ids)  # fmt: skip
        return ActualValue(metric=metric, value=dt.date.fromisoformat(days.pop()), unit=unit,
                           source_row_ids=ids, document_version_ids=doc_ids)  # fmt: skip
    present = [r for r in rows if r.value is not None]
    if not present:
        return ActualValue(metric=metric, unit=unit, missing=True,
                           source_row_ids=ids, document_version_ids=doc_ids)  # fmt: skip
    # Energy and durations add up over the period; ratios and percentages do not, so the
    # latest reading stands for the period.
    value: Decimal | None
    if unit in _SUMMED_UNITS:
        value = sum((r.value for r in present if r.value is not None), Decimal(0))
    else:
        value = present[-1].value
    return ActualValue(metric=metric, value=value, unit=unit,
                       source_row_ids=[r.id for r in present],
                       document_version_ids=doc_ids)  # fmt: skip
