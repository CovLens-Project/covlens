"""Actuals normalization, outage/document matching, signed terms and COD (03 §4.4, B-07).

This is the single place where local times become UTC (root CLAUDE.md). Nothing here
guesses: a timestamp without zone information is an error unless the caller states the
source zone, and a document is linked to an outage only by an explicit ID.
"""

import datetime as dt
import io
import json
import re
import uuid
from collections.abc import Mapping, Sequence
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pandas as pd  # type: ignore[import-untyped]
from pydantic import BaseModel, ConfigDict
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from covlens.db.models.documents import ActualSeries, Document, DocumentVersion, OutageEvent
from covlens.domain.types import DocumentRole

UNIT_MWH = "MWh"
UNIT_DAYS = "days"
UNIT_DATE = "date"
METRIC_CONTRACT_COD = "contract_cod"
METRIC_ACTUAL_COD = "actual_cod"

_ENERGY_TO_MWH = {"mwh": Decimal(1), "kwh": Decimal("0.001"), "gwh": Decimal(1000)}
_DURATION_TO_DAYS = {"days": Decimal(1), "hours": Decimal(1) / Decimal(24)}
_ENERGY_COLUMN = re.compile(r"^(?:energy|outage)_(mwh|kwh|gwh)$")
_SERIES_COLUMN = re.compile(r"^(?P<metric>.+)_(?P<unit>mwh|kwh|gwh|days|hours)$")
_OUTAGE_ID = re.compile(r"OUT-\d{4}-\d{2,}")
_START_COLUMNS = ("start", "start_ts", "start_utc")
_END_COLUMNS = ("end", "end_ts", "end_utc")
_TS_COLUMNS = ("ts", "timestamp", "date", "as_of")
# Descriptive columns of an operator report: they label the row, they are not measurements.
_LABEL_COLUMNS = frozenset(
    {"relevant_year", "period_start", "period_end", "status", "mock", "note"}
)
_DATE_ONLY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_COMMERCIAL_OPERATION = re.compile(
    r"commercial\s+operation|operaci[oó]n\s+comercial|\bcod\b", re.IGNORECASE
)
_APPROVAL_ROLES = {DocumentRole.APPROVAL.value, DocumentRole.NOTICE.value}


class ActualsError(ValueError):
    """Input that cannot be normalized without guessing."""


class NaiveTimestampError(ActualsError):
    """A timestamp has no zone information and no source zone was given."""


class SourceMeta(BaseModel):
    """What the uploader says about the file; the CSV itself carries no such facts."""

    model_config = ConfigDict(frozen=True)

    source_tz: str | None = None  # IANA name; applies only to timestamps without an offset


class OutageRow(BaseModel):
    model_config = ConfigDict(frozen=True)

    outage_id: str
    start_ts: dt.datetime
    end_ts: dt.datetime
    energy_mwh: Decimal | None
    source_row: int  # 1-based data row, for evidence


class SeriesPoint(BaseModel):
    model_config = ConfigDict(frozen=True)

    metric: str
    ts: dt.datetime
    value: Decimal | None
    unit: str
    source_row: int


def to_utc(raw: str, source_tz: str | None = None) -> dt.datetime:
    text = raw.strip()
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError as exc:
        raise ActualsError(f"not an ISO 8601 timestamp: {raw!r}") from exc
    if parsed.tzinfo is not None:
        return parsed.astimezone(dt.UTC)
    if source_tz is None:
        raise NaiveTimestampError(f"timestamp without a time zone: {raw!r}")
    try:
        zone = ZoneInfo(source_tz)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ActualsError(f"unknown time zone {source_tz!r}") from exc
    first = parsed.replace(tzinfo=zone, fold=0)
    second = parsed.replace(tzinfo=zone, fold=1)
    utc = first.astimezone(dt.UTC)
    # Gap first: inside a spring-forward gap the two folds also differ in offset.
    if utc.astimezone(zone).replace(tzinfo=None) != parsed:
        raise ActualsError(f"nonexistent local time (DST gap): {raw!r} in {source_tz}")
    if first.utcoffset() != second.utcoffset():
        raise ActualsError(f"ambiguous local time (DST fall back): {raw!r} in {source_tz}")
    return utc


def _decimal(raw: object, what: str) -> Decimal | None:
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        return None
    text = str(raw).strip().replace(",", "")
    if text == "":
        return None
    try:
        return Decimal(text)
    except InvalidOperation as exc:
        raise ActualsError(f"{what}: not a number: {raw!r}") from exc


def _read_csv(data: bytes) -> pd.DataFrame:
    try:
        frame = pd.read_csv(io.BytesIO(data), dtype=str, keep_default_na=False)
    except (pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeDecodeError) as exc:
        raise ActualsError(f"unreadable CSV: {exc}") from exc
    frame.columns = [str(c).strip().lower() for c in frame.columns]
    return frame


def _pick(frame: pd.DataFrame, names: Sequence[str], what: str) -> str:
    for name in names:
        if name in frame.columns:
            return name
    raise ActualsError(f"missing {what} column (one of {', '.join(names)})")


def read_outage_csv(data: bytes, meta: SourceMeta | None = None) -> list[OutageRow]:
    """Outage log: outage_id, start, end, and energy as `energy_<unit>` / `outage_<unit>`
    (unit in the column name), or `unavailable_mw` times the duration."""
    meta = meta or SourceMeta()
    frame = _read_csv(data)
    id_col = _pick(frame, ("outage_id",), "outage_id")
    start_col = _pick(frame, _START_COLUMNS, "start")
    end_col = _pick(frame, _END_COLUMNS, "end")
    energy_cols = [c for c in frame.columns if _ENERGY_COLUMN.match(c)]
    if len(energy_cols) > 1:
        raise ActualsError(f"more than one energy column: {energy_cols}")
    if not energy_cols and "unavailable_mw" not in frame.columns:
        raise ActualsError("missing energy column (energy_mwh, ...) or unavailable_mw")

    rows: list[OutageRow] = []
    seen: set[str] = set()
    for i, rec in enumerate(frame.to_dict("records"), start=1):
        outage_id = str(rec[id_col]).strip()
        if not outage_id:
            raise ActualsError(f"row {i}: empty outage_id")
        if outage_id in seen:
            raise ActualsError(f"row {i}: duplicate outage_id {outage_id}")
        seen.add(outage_id)
        start = to_utc(str(rec[start_col]), meta.source_tz)
        end = to_utc(str(rec[end_col]), meta.source_tz)
        if end <= start:
            raise ActualsError(f"row {i}: {outage_id} ends before it starts")
        energy: Decimal | None
        if energy_cols:
            unit = _ENERGY_COLUMN.fullmatch(energy_cols[0])
            if unit is None:  # unreachable: energy_cols were filtered by this pattern
                raise ActualsError(f"bad energy column {energy_cols[0]!r}")
            raw = _decimal(rec[energy_cols[0]], f"row {i}")
            energy = None if raw is None else raw * _ENERGY_TO_MWH[unit.group(1)]
        else:
            mw = _decimal(rec["unavailable_mw"], f"row {i}")
            hours = Decimal((end - start).total_seconds()) / Decimal(3600)
            energy = None if mw is None else mw * hours
        rows.append(
            OutageRow(
                outage_id=outage_id, start_ts=start, end_ts=end, energy_mwh=energy, source_row=i
            )
        )
    return rows


def read_series_csv(data: bytes, meta: SourceMeta | None = None) -> list[SeriesPoint]:
    """Operating report: a timestamp column plus value columns. A unit suffix in the column
    name (`_mwh`, `_kwh`, `_gwh`, `_days`, `_hours`) is converted to MWh or days; any other
    column is kept as is with unit `""` (the unit is not guessed)."""
    meta = meta or SourceMeta()
    frame = _read_csv(data)
    ts_col = _pick(frame, _TS_COLUMNS, "timestamp")
    points: list[SeriesPoint] = []
    for i, rec in enumerate(frame.to_dict("records"), start=1):
        raw_ts = str(rec[ts_col]).strip()
        if ts_col == "as_of" and _DATE_ONLY.match(raw_ts):
            # A report date is a calendar day, not a local time, so it needs no zone.
            ts = dt.datetime.fromisoformat(raw_ts).replace(tzinfo=dt.UTC)
        else:
            ts = to_utc(raw_ts, meta.source_tz)
        for col in frame.columns:
            if col == ts_col or col in _LABEL_COLUMNS:
                continue
            value = _decimal(rec[col], f"row {i} {col}")
            match = _SERIES_COLUMN.match(col)
            if match is None:
                points.append(SeriesPoint(metric=col, ts=ts, value=value, unit="", source_row=i))
                continue
            unit = match.group("unit")
            if unit in _ENERGY_TO_MWH:
                factor, out_unit = _ENERGY_TO_MWH[unit], UNIT_MWH
            else:
                factor, out_unit = _DURATION_TO_DAYS[unit], UNIT_DAYS
            points.append(
                SeriesPoint(
                    metric=match.group("metric"),
                    ts=ts,
                    value=None if value is None else value * factor,
                    unit=out_unit,
                    source_row=i,
                )
            )
    return points


class MilestoneCod(BaseModel):
    """The commercial-operation row of a milestone table. `actual_date` is None when empty."""

    model_config = ConfigDict(frozen=True)

    actual_date: dt.date | None
    source_row: int  # 1-based data row, used in the evidence id


def read_milestones_cod(data: bytes) -> MilestoneCod:
    """Milestone table (`milestone`, `planned_date`, `actual_date`, ...): the actual COD is the
    `actual_date` of the one commercial-operation row. Zero or several matching rows is an
    error, because picking one would be a guess. Other milestones are not stored."""
    frame = _read_csv(data)
    name_col = _pick(frame, ("milestone",), "milestone")
    date_col = _pick(frame, ("actual_date",), "actual_date")
    hits = [
        (i, rec)
        for i, rec in enumerate(frame.to_dict("records"), start=1)
        if _COMMERCIAL_OPERATION.search(str(rec[name_col]))
    ]
    if len(hits) != 1:
        raise ActualsError(f"expected one commercial operation milestone, found {len(hits)}")
    row, rec = hits[0]
    raw = str(rec[date_col]).strip()
    if not raw:
        return MilestoneCod(actual_date=None, source_row=row)
    try:
        return MilestoneCod(actual_date=dt.date.fromisoformat(raw), source_row=row)
    except ValueError as exc:
        raise ActualsError(f"row {row}: actual_date is not an ISO 8601 date: {raw!r}") from exc


def save_series(
    session: Session, document_version_id: uuid.UUID, points: Sequence[SeriesPoint]
) -> int:
    """Replace the version's series rows, so a re-run never duplicates them."""
    session.execute(
        delete(ActualSeries).where(ActualSeries.document_version_id == document_version_id)
    )
    for p in points:
        session.add(
            ActualSeries(
                document_version_id=document_version_id,
                metric=p.metric,
                ts=p.ts,
                value=p.value,
                unit=p.unit or None,
                flags={"source_row": p.source_row, "missing": p.value is None},
            )
        )
    session.flush()
    return len(points)


def save_outages(
    session: Session, document_version_id: uuid.UUID, rows: Sequence[OutageRow]
) -> list[OutageEvent]:
    """Upsert by (version, outage_id). Existing document links are kept."""
    existing = {
        e.outage_id: e
        for e in session.scalars(
            select(OutageEvent).where(OutageEvent.document_version_id == document_version_id)
        )
    }
    saved: list[OutageEvent] = []
    for row in rows:
        event = existing.pop(row.outage_id, None)
        if event is None:
            event = OutageEvent(document_version_id=document_version_id, outage_id=row.outage_id)
            session.add(event)
        event.start_ts, event.end_ts, event.energy_mwh = row.start_ts, row.end_ts, row.energy_mwh
        saved.append(event)
    for stale in existing.values():  # rows that left the file
        session.delete(stale)
    session.flush()
    return saved


# --- pairing outages with approval / notice documents -------------------------------------


def outage_id_from_text(text: str) -> str | None:
    """`OUT-YYYY-NN` in a title or file name. Two different IDs in one text is ambiguous."""
    found = set(_OUTAGE_ID.findall(text))
    return found.pop() if len(found) == 1 else None


class OutageDocLink(BaseModel):
    """A person's explicit link; its role comes from the document, not from the caller."""

    model_config = ConfigDict(frozen=True)

    outage_id: str
    document_version_id: uuid.UUID


class MatchResult(BaseModel):
    approval: dict[str, uuid.UUID]
    notice: dict[str, uuid.UUID]


def match_outage_documents(
    session: Session,
    project_id: uuid.UUID,
    outage_version_id: uuid.UUID,
    manual_links: Sequence[OutageDocLink] = (),
) -> MatchResult:
    """Set approval/notice versions on the outage rows. Manual links win over name matching.

    A name match needs exactly one document per (outage, role); two candidates are an error
    for a person to resolve with a manual link. Only role `approval` can later allow a
    deduction; `notice` is stored for evidence.
    """
    events = {
        e.outage_id: e
        for e in session.scalars(
            select(OutageEvent).where(OutageEvent.document_version_id == outage_version_id)
        )
    }
    approval: dict[str, uuid.UUID] = {}
    notice: dict[str, uuid.UUID] = {}

    def target(role: str) -> dict[str, uuid.UUID]:
        return approval if role == DocumentRole.APPROVAL.value else notice

    manual: set[tuple[str, str]] = set()
    for link in manual_links:
        if link.outage_id not in events:
            raise ActualsError(f"manual link for unknown outage {link.outage_id}")
        role = session.scalar(
            select(Document.role)
            .join(DocumentVersion, DocumentVersion.document_id == Document.id)
            .where(DocumentVersion.id == link.document_version_id)
        )
        if role not in _APPROVAL_ROLES:
            raise ActualsError(f"document {link.document_version_id} has role {role!r}")
        if (link.outage_id, role) in manual:
            raise ActualsError(f"two manual {role} links for {link.outage_id}")
        manual.add((link.outage_id, role))
        target(role)[link.outage_id] = link.document_version_id

    candidates: dict[tuple[str, str], list[uuid.UUID]] = {}
    docs = session.execute(
        select(Document).where(
            Document.project_id == project_id, Document.role.in_(_APPROVAL_ROLES)
        )
    ).scalars()
    for doc in docs:
        version = session.scalars(
            select(DocumentVersion)
            .where(DocumentVersion.document_id == doc.id)
            .order_by(DocumentVersion.created_at.desc(), DocumentVersion.id)
        ).first()
        if version is None:
            continue
        outage_id = outage_id_from_text(doc.title) or outage_id_from_text(
            version.s3_key.rsplit("/", 1)[-1]
        )
        if outage_id is not None and outage_id in events:
            candidates.setdefault((outage_id, doc.role), []).append(version.id)
    for (outage_id, role), versions in candidates.items():
        if (outage_id, role) in manual:
            continue
        if len(versions) > 1:
            raise ActualsError(f"{len(versions)} {role} documents match {outage_id}; link one")
        target(role)[outage_id] = versions[0]

    for outage_id, version_id in approval.items():
        events[outage_id].approval_doc_version_id = version_id
    for outage_id, version_id in notice.items():
        events[outage_id].notice_doc_version_id = version_id
    session.flush()
    return MatchResult(approval=approval, notice=notice)


def is_deductible(event: OutageEvent) -> bool:
    """04 §2.2: a deduction needs an approval document, a notice never counts."""
    return event.approval_doc_version_id is not None


# --- signed terms and COD ------------------------------------------------------------------


class SignedTerms(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    contract_cod: dt.date
    source_key: str = "contract_cod"  # which key the date was read from (evidence)


def _terms_date(value: Any, key: str) -> dt.date:
    # A date, or `{"value": date, ...}` as the demo summary writes it.
    if isinstance(value, Mapping):
        value = value.get("value")
    if not isinstance(value, str):
        raise ActualsError(f"signed terms {key} is not a date")
    try:
        return dt.date.fromisoformat(value)
    except ValueError as exc:
        raise ActualsError(f"signed terms {key} is not an ISO 8601 date: {value!r}") from exc


def read_signed_terms(data: bytes | str | Mapping[str, Any]) -> SignedTerms:
    """The signed-terms summary JSON (role `signed_terms`). Only the COD is used here: the
    top-level `contract_cod`, or `fecha_operacion_comercial.value`. Both present and
    different is an error."""
    payload: Any = data
    if isinstance(data, bytes | str):
        try:
            payload = json.loads(data)
        except json.JSONDecodeError as exc:
            raise ActualsError(f"signed terms is not JSON: {exc}") from exc
    if not isinstance(payload, Mapping):
        raise ActualsError("signed terms has no valid contract_cod: not an object")
    found = {
        key: _terms_date(payload[key], key)
        for key in ("contract_cod", "fecha_operacion_comercial")
        if key in payload
    }
    if not found:
        raise ActualsError("signed terms has no valid contract_cod")
    if len(set(found.values())) > 1:
        raise ActualsError(f"signed terms COD keys disagree: {sorted(found)}")
    key = next(iter(found))
    return SignedTerms(contract_cod=found[key], source_key=key)


def _save_date_row(
    session: Session,
    document_version_id: uuid.UUID,
    metric: str,
    day: dt.date,
    evidence_id: str,
) -> ActualSeries:
    session.execute(
        delete(ActualSeries).where(
            ActualSeries.document_version_id == document_version_id, ActualSeries.metric == metric
        )
    )
    row = ActualSeries(
        document_version_id=document_version_id,
        metric=metric,
        ts=dt.datetime.combine(day, dt.time(), tzinfo=dt.UTC),
        value=None,
        unit=UNIT_DATE,
        flags={"date": day.isoformat(), "evidence_id": evidence_id},
    )
    session.add(row)
    session.flush()
    return row


def save_contract_cod(
    session: Session, signed_terms_version_id: uuid.UUID, terms: SignedTerms
) -> ActualSeries:
    return _save_date_row(
        session,
        signed_terms_version_id,
        METRIC_CONTRACT_COD,
        terms.contract_cod,
        f"doc:{signed_terms_version_id}",
    )


def save_actual_cod(
    session: Session, document_version_id: uuid.UUID, cod_date: dt.date, evidence_id: str
) -> ActualSeries:
    """The commissioning certificate's date, passed in as structured input or a value a person
    transcribed. The PDF body is not interpreted here; `evidence_id` points at where it came
    from (for example `doc:<version id>:p2`)."""
    if not evidence_id.strip():
        raise ActualsError("actual COD needs an evidence_id")
    return _save_date_row(session, document_version_id, METRIC_ACTUAL_COD, cod_date, evidence_id)
