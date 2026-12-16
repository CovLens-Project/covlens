"""`fetch_market_prices`: Elexon Insights reference prices (03 §4.4, §5; 07 B-08).

Reference only, never a verdict input (SR-16). Any failure surfaces as `MarketUnavailable`
and the caller turns it into a `market_unavailable` warning.

Paths and limits, checked against the live API on 2026-12-17 (D-45):

- MID: `GET /datasets/MID?from=&to=` (ISO instants, both ends inclusive). One request may not
  span more than 7 days (400 otherwise), so a period is cut into windows of 7 whole UTC days
  that end at 23:30 of their last day: no item is returned twice. Two providers answer for
  the same half hour (`APXMIDP`, `N2EXMIDP`); N2EX sends zero price and zero volume rows
  when it did not trade. Only rows with volume > 0 are summarized, per provider.
- System Prices: `GET /balancing/settlement/system-prices/{settlementDate}`, one day per
  request (there is no range path), so a year is 365 requests, at most 4 at a time.
- Times come from `startTime` (UTC). `settlementPeriod` is a local half-hour number and is
  never used to compute a time.
- Only connection errors, timeouts, 5xx and 429 are retried (fixed count). Other 4xx fail.

Period meaning: `start` and `end` are dates, both days included, in UTC.
"""

import asyncio
import datetime as dt
import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal, cast, get_args

import anyio
import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.db.models import MarketSnapshot
from covlens.storage.s3 import S3Storage

logger = logging.getLogger("covlens.tools")

Indicator = Literal["MID", "SYSTEM_PRICE"]
PROVIDER = "elexon"

MID_PATH = "/datasets/MID"
SYSTEM_PRICES_PATH = "/balancing/settlement/system-prices/{day}"
MID_WINDOW_DAYS = 7
SYSTEM_PRICE_CONCURRENCY = 4
MAX_ATTEMPTS = 3
DEFAULT_BACKOFF_S = 0.5

LICENSE_URL = (
    "https://www.elexon.co.uk/bsc/data/balancing-mechanism-reporting-agent/"
    "copyright-licence-bmrs-data/"
)
SYSTEM_FIELDS = ("system_sell", "systemSellPrice"), ("system_buy", "systemBuyPrice")
_CENT = Decimal("0.01")
_RETRY_STATUS = frozenset({429})


class MarketUnavailable(Exception):
    """The reference prices could not be fetched. `status_code` is set for HTTP answers."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class RequestRecord:
    """What one request cost, for the smoke script. Never holds the body."""

    path: str
    status_code: int
    attempts: int
    seconds: float


class ElexonClient:
    """GET with a fixed retry count. The httpx client (base URL, timeout) is owned by the caller."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        *,
        backoff_s: float = DEFAULT_BACKOFF_S,
        max_attempts: int = MAX_ATTEMPTS,
        on_request: Callable[[RequestRecord], None] | None = None,
    ) -> None:
        self._http = http
        self._backoff_s = backoff_s
        self._max_attempts = max_attempts
        self._on_request = on_request

    async def get_json(self, path: str, params: dict[str, str] | None = None) -> Any:
        started = anyio.current_time()
        last = "no attempt"
        status: int | None = None
        for attempt in range(1, self._max_attempts + 1):
            status = None
            try:
                response = await self._http.get(path, params=params)
            except httpx.TransportError as exc:
                last = type(exc).__name__
            else:
                status = response.status_code
                if status < 400:
                    self._record(path, status, attempt, started)
                    try:
                        return response.json()
                    except ValueError as exc:
                        raise MarketUnavailable("response is not JSON", status_code=status) from exc
                last = f"HTTP {status}"
                if status < 500 and status not in _RETRY_STATUS:
                    self._record(path, status, attempt, started)
                    raise MarketUnavailable(f"{path} rejected: {last}", status_code=status)
            if attempt < self._max_attempts:
                await asyncio.sleep(self._backoff_s * 2 ** (attempt - 1))
        self._record(path, status or 0, self._max_attempts, started)
        raise MarketUnavailable(
            f"{path} failed after {self._max_attempts} attempts: {last}", status_code=status
        )

    def _record(self, path: str, status: int, attempts: int, started: float) -> None:
        if self._on_request is not None:
            self._on_request(RequestRecord(path, status, attempts, anyio.current_time() - started))


@dataclass(frozen=True)
class Request:
    path: str
    params: dict[str, str]
    day: dt.date  # first day the request covers


@dataclass(frozen=True)
class MarketData:
    """Raw answers in request order (before any processing) and the summary computed from them."""

    chunks: list[dict[str, Any]]
    summary: dict[str, Any]


def _instant(day: dt.date, time: str) -> str:
    return f"{day.isoformat()}T{time}Z"


def plan_requests(indicator: Indicator, start: dt.date, end: dt.date) -> list[Request]:
    if end < start:
        raise ValueError("period end is before its start")
    if indicator == "MID":
        requests: list[Request] = []
        day = start
        while day <= end:
            last = min(day + dt.timedelta(days=MID_WINDOW_DAYS - 1), end)
            params = {"from": _instant(day, "00:00:00"), "to": _instant(last, "23:30:00")}
            requests.append(Request(MID_PATH, params, day))
            day = last + dt.timedelta(days=1)
        return requests
    return [
        Request(SYSTEM_PRICES_PATH.format(day=d.isoformat()), {}, d)
        for d in (start + dt.timedelta(days=i) for i in range((end - start).days + 1))
    ]


def _money(value: Decimal) -> str:
    return str(value.quantize(_CENT, rounding=ROUND_HALF_UP))


def _decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    return Decimal(str(value))


def _stats(prices: list[Decimal]) -> dict[str, Any]:
    if not prices:
        return {"count": 0, "min": None, "max": None, "mean": None}
    mean = sum(prices, Decimal(0)) / len(prices)
    return {
        "count": len(prices),
        "min": _money(min(prices)),
        "max": _money(max(prices)),
        "mean": _money(mean),
    }


def _rows(body: Any) -> list[dict[str, Any]]:
    data = body.get("data") if isinstance(body, dict) else body
    if not isinstance(data, list):
        raise MarketUnavailable("response has no data list")
    return [row for row in data if isinstance(row, dict)]


def _utc_day(start_time: Any) -> dt.date | None:
    if not isinstance(start_time, str):
        return None
    return dt.datetime.fromisoformat(start_time.replace("Z", "+00:00")).astimezone(dt.UTC).date()


def summarize(
    indicator: Indicator, start: dt.date, end: dt.date, chunks: list[dict[str, Any]]
) -> dict[str, Any]:
    days_expected = (end - start).days + 1
    covered: set[dt.date] = set()
    series: dict[str, list[Decimal]] = {}
    record_count = 0
    for chunk in chunks:
        rows = _rows(chunk["body"])
        record_count += len(rows)
        if indicator == "MID":
            for row in rows:
                price, volume = _decimal(row.get("price")), _decimal(row.get("volume"))
                day = _utc_day(row.get("startTime"))
                if price is None or volume is None or volume <= 0 or day is None:
                    continue  # a provider that did not trade sends zero rows
                series.setdefault(str(row.get("dataProvider")), []).append(price)
                covered.add(day)
        else:
            if rows:
                covered.add(dt.date.fromisoformat(chunk["day"]))
            for row in rows:
                for name, field in SYSTEM_FIELDS:
                    price = _decimal(row.get(field))
                    if price is not None:
                        series.setdefault(name, []).append(price)
    covered_days = len([d for d in covered if start <= d <= end])
    return {
        "indicator": indicator,
        "period": {"start": start.isoformat(), "end": end.isoformat()},
        "requests": len(chunks),
        "record_count": record_count,
        "days_expected": days_expected,
        "days_covered": covered_days,
        "days_missing": days_expected - covered_days,
        "series": {name: _stats(prices) for name, prices in sorted(series.items())},
    }


async def collect_market(
    client: ElexonClient, indicator: Indicator, start: dt.date, end: dt.date
) -> MarketData:
    """Fetch, split and summarize. No database or S3, so the smoke script can run it as is."""
    if indicator not in get_args(Indicator):
        raise ValueError(f"unknown market indicator: {indicator}")
    requests = plan_requests(indicator, start, end)
    gate = asyncio.Semaphore(SYSTEM_PRICE_CONCURRENCY)

    async def one(request: Request) -> dict[str, Any]:
        async with gate:
            body = await client.get_json(request.path, request.params or None)
        return {
            "path": request.path,
            "params": request.params,
            "day": request.day.isoformat(),
            "body": body,
        }

    chunks = list(await asyncio.gather(*(one(r) for r in requests)))  # gather keeps order
    return MarketData(chunks=chunks, summary=summarize(indicator, start, end, chunks))


def attribution(end: dt.date) -> str:
    return (
        f"Contains BMRS data © Elexon Limited copyright and database right {end.year}.\n"
        f"{LICENSE_URL}"
    )


def snapshot_key(run_id: uuid.UUID, indicator: str, start: dt.date, end: dt.date) -> str:
    return f"runs/{run_id}/market/{indicator}_{start.isoformat()}_{end.isoformat()}.json"


def _bounds(start: dt.date, end: dt.date) -> tuple[dt.datetime, dt.datetime]:
    """Stored as the half-open instant range [start 00:00Z, day after end 00:00Z)."""
    first = dt.datetime.combine(start, dt.time(), dt.UTC)
    return first, dt.datetime.combine(end + dt.timedelta(days=1), dt.time(), dt.UTC)


async def fetch_market_prices(
    session: AsyncSession,
    storage: S3Storage,
    client: ElexonClient,
    *,
    run_id: uuid.UUID,
    indicator: Indicator,
    start: dt.date,
    end: dt.date,
) -> MarketSnapshot:
    """Return the snapshot for (run, indicator, period), fetching it only the first time.

    The caller owns the transaction. The raw answers go to S3 as received, wrapped in one JSON
    object in request order.
    """
    period_start, period_end = _bounds(start, end)
    existing = await session.scalar(
        select(MarketSnapshot).where(
            MarketSnapshot.run_id == run_id,
            MarketSnapshot.provider == PROVIDER,
            MarketSnapshot.indicator == indicator,
            MarketSnapshot.period_start == period_start,
            MarketSnapshot.period_end == period_end,
        )
    )
    if existing is not None:
        return existing
    data = await collect_market(client, indicator, start, end)
    key = snapshot_key(run_id, indicator, start, end)
    raw = json.dumps(
        {"provider": PROVIDER, "indicator": indicator, "chunks": data.chunks}, ensure_ascii=False
    ).encode()
    await anyio.to_thread.run_sync(storage.put_bytes, key, raw, "application/json")
    snapshot = MarketSnapshot(
        run_id=run_id,
        provider=PROVIDER,
        indicator=indicator,
        period_start=period_start,
        period_end=period_end,
        s3_key=key,
        summary=data.summary,
        fetched_at=dt.datetime.now(dt.UTC),
        attribution=attribution(end),
    )
    session.add(snapshot)
    await session.flush()
    logger.info(
        "market snapshot saved",
        extra={"indicator": indicator, "snapshot_id": str(snapshot.id), "s3_key": key},
    )
    return snapshot


def make_market_fetcher(
    sessions: async_sessionmaker[AsyncSession], storage: S3Storage, client: ElexonClient
) -> Callable[[uuid.UUID, str, dt.date, dt.date], Awaitable[Any]]:
    """The fetcher the graph's prep node calls: one short transaction per snapshot."""

    async def fetch(run_id: uuid.UUID, indicator: str, start: dt.date, end: dt.date) -> Any:
        async with sessions() as session, session.begin():
            snapshot = await fetch_market_prices(
                session,
                storage,
                client,
                run_id=run_id,
                indicator=cast(Indicator, indicator),
                start=start,
                end=end,
            )
            return snapshot.id

    return fetch
