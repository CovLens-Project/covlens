"""B-08: Elexon market price adapter, with httpx.MockTransport and invented MOCK answers."""

import datetime as dt
import json
import os
import re
import uuid
from collections.abc import Callable
from typing import Any

import boto3
import httpx
import pytest
from botocore.exceptions import ClientError
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from covlens.storage.s3 import S3Storage
from covlens.tools.market import (
    LICENSE_URL,
    ElexonClient,
    MarketUnavailable,
    RequestRecord,
    collect_market,
    fetch_market_prices,
    plan_requests,
)

BUCKET = "covlens-test"
Sessions = async_sessionmaker[AsyncSession]
D = dt.date


class Elexon:
    """A MockTransport that records requests and answers by path."""

    def __init__(self, handler: Callable[[httpx.Request], httpx.Response]) -> None:
        self.requests: list[httpx.Request] = []
        self._handler = handler
        self.client = httpx.AsyncClient(
            transport=httpx.MockTransport(self._answer), base_url="https://elexon.mock/api/v1"
        )

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self._handler(request)

    def adapter(self, **kwargs: Any) -> ElexonClient:
        return ElexonClient(self.client, backoff_s=0, **kwargs)


def mid_row(day: str, hh: int, provider: str, price: float, volume: float) -> dict[str, Any]:
    return {
        "dataset": "MID",
        "startTime": f"{day}T{hh // 2:02d}:{30 * (hh % 2):02d}:00Z",
        "dataProvider": provider,
        "settlementDate": day,
        "settlementPeriod": hh + 1,
        "price": price,
        "volume": volume,
    }


def mid_handler(request: httpx.Request) -> httpx.Response:
    day = request.url.params["from"][:10]
    return httpx.Response(
        200,
        json={
            "data": [
                mid_row(day, 1, "APXMIDP", 70.105, 10.0),
                mid_row(day, 0, "APXMIDP", 50.0, 20.0),
                mid_row(day, 1, "N2EXMIDP", 0.0, 0.0),
                mid_row(day, 0, "N2EXMIDP", 60.0, 5.0),
            ]
        },
    )


def system_row(day: str, period: int, sell: float | None, buy: float | None) -> dict[str, Any]:
    return {
        "settlementDate": day,
        "settlementPeriod": period,
        "startTime": f"{day}T00:00:00Z",
        "createdDateTime": f"{day}T01:00:00Z",
        "systemSellPrice": sell,
        "systemBuyPrice": buy,
        "netImbalanceVolume": None,
        "bsadDefaulted": False,
        "priceDerivationCode": "N",
    }


def system_handler(request: httpx.Request) -> httpx.Response:
    day = request.url.path.rsplit("/", 1)[1]
    n = 50 if day == "2025-10-26" else 48  # MOCK: the clocks go back that day
    rows = [system_row(day, p, 120.04999999999998, 120.04999999999998) for p in range(1, n + 1)]
    rows[0] = system_row(day, 1, None, 100.0)
    return httpx.Response(200, json={"metadata": {"datasets": ["DISEBSP"]}, "data": rows})


# --- request planning -------------------------------------------------------------------------


@pytest.mark.parametrize("days", [1, 7, 8, 14, 15])
def test_mid_windows_are_at_most_seven_days_and_never_overlap(days: int) -> None:
    start = D(2025, 11, 1)
    end = start + dt.timedelta(days=days - 1)
    requests = plan_requests("MID", start, end)
    assert len(requests) == -(-days // 7)
    previous_to: dt.datetime | None = None
    for request in requests:
        assert set(request.params) == {"from", "to"}
        first = dt.datetime.fromisoformat(request.params["from"])
        last = dt.datetime.fromisoformat(request.params["to"])
        assert last - first < dt.timedelta(days=7)  # the API rejects more than 7 days
        if previous_to is None:
            assert first.date() == start
        else:
            assert first - previous_to == dt.timedelta(minutes=30)  # nothing twice, nothing lost
        previous_to = last
    assert previous_to is not None and previous_to.date() == end


def test_system_price_is_one_request_per_day() -> None:
    requests = plan_requests("SYSTEM_PRICE", D(2025, 10, 25), D(2025, 10, 27))
    assert [r.path for r in requests] == [
        f"/balancing/settlement/system-prices/2025-10-{d}" for d in (25, 26, 27)
    ]
    assert all(r.params == {} for r in requests)


# --- summaries --------------------------------------------------------------------------------


async def test_mid_summary_is_per_provider_and_skips_zero_volume_rows() -> None:
    elexon = Elexon(mid_handler)
    data = await collect_market(elexon.adapter(), "MID", D(2025, 11, 1), D(2025, 11, 10))
    assert [r.url.params["from"] for r in elexon.requests] == [
        "2025-11-01T00:00:00Z",
        "2025-11-08T00:00:00Z",
    ]
    series = data.summary["series"]
    assert set(series) == {"APXMIDP", "N2EXMIDP"}  # never merged
    assert series["APXMIDP"] == {"count": 4, "min": "50.00", "max": "70.11", "mean": "60.05"}
    assert series["N2EXMIDP"]["count"] == 2  # the 0/0 rows are gone
    assert series["N2EXMIDP"]["min"] == "60.00"
    assert data.summary["record_count"] == 8
    assert data.summary["days_expected"] == 10
    assert data.summary["days_covered"] == 2  # the mock answers only on each window's first day
    assert data.summary["days_missing"] == 8


async def test_system_price_summary_rounds_floats_and_allows_null_fields() -> None:
    elexon = Elexon(system_handler)
    data = await collect_market(elexon.adapter(), "SYSTEM_PRICE", D(2025, 10, 25), D(2025, 10, 27))
    assert [r.url.path.rsplit("/", 1)[1] for r in elexon.requests] == [
        "2025-10-25",
        "2025-10-26",
        "2025-10-27",
    ]
    assert data.summary["record_count"] == 48 + 50 + 48  # the 50-row day is accepted
    sell = data.summary["series"]["system_sell"]
    buy = data.summary["series"]["system_buy"]
    assert sell["count"] == 146 - 3  # one null sell price per day
    assert (sell["min"], sell["max"], sell["mean"]) == ("120.05", "120.05", "120.05")
    assert buy["count"] == 146
    assert buy["min"] == "100.00"
    assert data.summary["days_covered"] == 3
    assert data.summary["days_missing"] == 0


async def test_system_price_day_without_rows_counts_as_missing() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("2025-10-26"):
            return httpx.Response(200, json={"metadata": {}, "data": []})
        return system_handler(request)

    data = await collect_market(
        Elexon(handler).adapter(), "SYSTEM_PRICE", D(2025, 10, 25), D(2025, 10, 27)
    )
    assert (data.summary["days_covered"], data.summary["days_missing"]) == (2, 1)


# --- retries ----------------------------------------------------------------------------------


def flaky(failures: int, status: int) -> Callable[[httpx.Request], httpx.Response]:
    left = {"n": failures}

    def handler(request: httpx.Request) -> httpx.Response:
        if left["n"] > 0:
            left["n"] -= 1
            return httpx.Response(status, text="MOCK upstream trouble")
        return httpx.Response(200, json={"data": []})

    return handler


async def test_two_server_errors_then_success_succeeds() -> None:
    elexon = Elexon(flaky(2, 503))
    records: list[RequestRecord] = []
    body = await elexon.adapter(on_request=records.append).get_json("/datasets/MID")
    assert body == {"data": []}
    assert len(elexon.requests) == 3
    assert [(r.status_code, r.attempts) for r in records] == [(200, 3)]


async def test_rate_limit_is_retried() -> None:
    elexon = Elexon(flaky(1, 429))
    await elexon.adapter().get_json("/datasets/MID")
    assert len(elexon.requests) == 2


async def test_connection_error_is_retried_and_then_given_up() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("MOCK offline", request=request)

    elexon = Elexon(handler)
    with pytest.raises(MarketUnavailable, match="3 attempts"):
        await elexon.adapter().get_json("/datasets/MID")
    assert len(elexon.requests) == 3


async def test_a_client_error_fails_at_once() -> None:
    problem = {"title": "Bad Request", "status": 400, "errors": {"": ["must not exceed 7 days"]}}
    elexon = Elexon(lambda request: httpx.Response(400, json=problem))
    with pytest.raises(MarketUnavailable) as raised:
        await elexon.adapter().get_json("/datasets/MID")
    assert raised.value.status_code == 400
    assert len(elexon.requests) == 1


async def test_three_server_errors_in_a_row_fail() -> None:
    elexon = Elexon(flaky(5, 500))
    with pytest.raises(MarketUnavailable) as raised:
        await elexon.adapter().get_json("/datasets/MID")
    assert raised.value.status_code == 500
    assert len(elexon.requests) == 3


async def test_a_failed_chunk_fails_the_whole_fetch() -> None:
    elexon = Elexon(lambda request: httpx.Response(404, json={"statusCode": 404, "message": "x"}))
    with pytest.raises(MarketUnavailable):
        await collect_market(elexon.adapter(), "SYSTEM_PRICE", D(2025, 1, 1), D(2025, 1, 2))


# --- storage and snapshot row -----------------------------------------------------------------


@pytest.fixture(scope="module")
def storage() -> S3Storage:
    endpoint = os.environ.get("S3_ENDPOINT_URL")
    if not endpoint:
        pytest.fail("S3_ENDPOINT_URL is not set (see tests/storage/conftest.py)")
    client = boto3.client("s3", endpoint_url=endpoint, region_name="us-east-1")
    try:
        client.head_bucket(Bucket=BUCKET)
    except ClientError:
        client.create_bucket(Bucket=BUCKET)
    return S3Storage(bucket=BUCKET, endpoint_url=endpoint, region="us-east-1")


@pytest.fixture
def run_id(migrated_engine: Engine) -> uuid.UUID:
    tag = uuid.uuid4().hex[:8]
    with migrated_engine.begin() as conn:
        user = conn.execute(
            text(
                "INSERT INTO users (email, password_hash, role, display_name) "
                "VALUES (:e, 'h', 'operator', 'u') RETURNING id"
            ),
            {"e": f"{tag}@x.test"},
        ).scalar_one()
        project = conn.execute(
            text(
                "INSERT INTO projects (code, name, language, config_key) "
                "VALUES (:c, 'MOCK_market', 'en', 'vl') RETURNING id"
            ),
            {"c": f"M{tag}"},
        ).scalar_one()
        run = conn.execute(
            text(
                "INSERT INTO runs (project_id, run_no, period_start, period_end, tz, "
                "reference_date, status, missing, requested_by) VALUES "
                "(:p, :n, '2025-11-01', '2025-11-10', 'UTC', '2025-12-01', 'queued', '{}', :u) "
                "RETURNING id"
            ),
            {"p": project, "n": f"R-{tag}", "u": user},
        ).scalar_one()
    assert isinstance(run, uuid.UUID)
    return run


async def test_raw_answers_go_to_s3_and_the_snapshot_row_is_filled(
    sessions: Sessions, storage: S3Storage, run_id: uuid.UUID
) -> None:
    elexon = Elexon(mid_handler)
    async with sessions() as session, session.begin():
        snapshot = await fetch_market_prices(
            session,
            storage,
            elexon.adapter(),
            run_id=run_id,
            indicator="MID",
            start=D(2025, 11, 1),
            end=D(2025, 11, 10),
        )
    assert snapshot.provider == "elexon"
    assert snapshot.indicator == "MID"
    assert snapshot.s3_key == f"runs/{run_id}/market/MID_2025-11-01_2025-11-10.json"
    assert snapshot.period_start == dt.datetime(2025, 11, 1, tzinfo=dt.UTC)
    assert snapshot.period_end == dt.datetime(2025, 11, 11, tzinfo=dt.UTC)
    assert snapshot.summary["series"]["APXMIDP"]["count"] == 4
    assert re.fullmatch(
        r"Contains BMRS data © Elexon Limited copyright and database right 2025\.\n"
        + re.escape(LICENSE_URL),
        snapshot.attribution,
    )

    stored = json.loads(storage.read_bytes(snapshot.s3_key))
    assert [c["params"]["from"] for c in stored["chunks"]] == [
        "2025-11-01T00:00:00Z",
        "2025-11-08T00:00:00Z",
    ]
    # As received: the zero-volume N2EX rows are still there.
    assert len(stored["chunks"][0]["body"]["data"]) == 4


async def test_attribution_year_is_the_end_year_of_the_period(
    sessions: Sessions, storage: S3Storage, run_id: uuid.UUID
) -> None:
    async with sessions() as session, session.begin():
        snapshot = await fetch_market_prices(
            session,
            storage,
            Elexon(mid_handler).adapter(),
            run_id=run_id,
            indicator="MID",
            start=D(2025, 12, 30),
            end=D(2026, 1, 2),
        )
    assert "right 2026." in snapshot.attribution


async def test_the_same_request_twice_fetches_once(
    sessions: Sessions, storage: S3Storage, run_id: uuid.UUID
) -> None:
    elexon = Elexon(mid_handler)
    ids = []
    for _ in range(2):
        async with sessions() as session, session.begin():
            snapshot = await fetch_market_prices(
                session,
                storage,
                elexon.adapter(),
                run_id=run_id,
                indicator="MID",
                start=D(2025, 11, 1),
                end=D(2025, 11, 3),
            )
            ids.append(snapshot.id)
    assert ids[0] == ids[1]
    assert len(elexon.requests) == 1


async def test_a_failed_fetch_leaves_no_row(
    sessions: Sessions, storage: S3Storage, run_id: uuid.UUID, migrated_engine: Engine
) -> None:
    elexon = Elexon(lambda request: httpx.Response(500))
    with pytest.raises(MarketUnavailable):
        async with sessions() as session, session.begin():
            await fetch_market_prices(
                session,
                storage,
                elexon.adapter(),
                run_id=run_id,
                indicator="SYSTEM_PRICE",
                start=D(2025, 11, 1),
                end=D(2025, 11, 1),
            )
    with migrated_engine.connect() as conn:
        count = conn.execute(
            text("SELECT count(*) FROM market_snapshots WHERE run_id = :r"), {"r": run_id}
        ).scalar_one()
    assert count == 0
