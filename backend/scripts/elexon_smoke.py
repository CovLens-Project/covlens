"""Real-call check of the Elexon adapter.

Usage: `python scripts/elexon_smoke.py MID 2026-11-01 2026-11-10`.

Runs the same split, retry and summary code as the worker, but writes nothing (no database,
no S3) and prints no response body or price list: only paths, status codes, counts and the
summary statistics.
"""

import argparse
import asyncio
import datetime as dt
import json
import sys
import time
from typing import cast

import httpx

from covlens.settings import get_settings
from covlens.tools.market import (
    ElexonClient,
    Indicator,
    MarketUnavailable,
    RequestRecord,
    attribution,
    collect_market,
)


async def main(indicator: Indicator, start: dt.date, end: dt.date) -> int:
    settings = get_settings()
    records: list[RequestRecord] = []
    began = time.monotonic()
    async with httpx.AsyncClient(
        base_url=settings.elexon_base_url, timeout=settings.elexon_timeout_seconds
    ) as http:
        client = ElexonClient(
            http, backoff_s=settings.elexon_retry_backoff_seconds, on_request=records.append
        )
        try:
            data = await collect_market(client, indicator, start, end)
        except MarketUnavailable as exc:
            print(f"FAILED: {exc} (status {exc.status_code})")
            _print_records(records)
            return 1
    _print_records(records)
    print(f"chunks: {len(data.chunks)}  elapsed: {time.monotonic() - began:.1f}s")
    print(json.dumps(data.summary, indent=2, ensure_ascii=False))
    print(attribution(end))
    return 0


def _print_records(records: list[RequestRecord]) -> None:
    for r in sorted(records, key=lambda r: r.path):
        print(f"{r.status_code} attempts={r.attempts} {r.seconds:.1f}s {r.path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("indicator", choices=["MID", "SYSTEM_PRICE"])
    parser.add_argument("start", type=dt.date.fromisoformat)
    parser.add_argument("end", type=dt.date.fromisoformat)
    args = parser.parse_args()
    sys.exit(asyncio.run(main(cast(Indicator, args.indicator), args.start, args.end)))
