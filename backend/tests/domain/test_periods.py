"""D-35: check periods and the periods that are due, with time zone edges."""

import datetime as dt
from zoneinfo import ZoneInfoNotFoundError

import pytest

from covlens.domain.periods import (
    CheckPeriod,
    due_periods,
    local_date,
    parse_period_key,
    period_containing,
)
from covlens.domain.types import CheckCycle

D = dt.date
UTC = dt.UTC


def at(*args: int) -> dt.datetime:
    return dt.datetime(*args, tzinfo=UTC)


@pytest.mark.parametrize(
    ("day", "start", "end"),
    [
        (D(2026, 1, 1), D(2026, 1, 1), D(2026, 3, 31)),
        (D(2026, 3, 31), D(2026, 1, 1), D(2026, 3, 31)),
        (D(2026, 4, 1), D(2026, 4, 1), D(2026, 6, 30)),
        (D(2026, 12, 31), D(2026, 10, 1), D(2026, 12, 31)),
        (D(2024, 2, 10), D(2024, 1, 1), D(2024, 3, 31)),
    ],
)
def test_quarter_is_the_calendar_quarter(day: dt.date, start: dt.date, end: dt.date) -> None:
    assert period_containing(day, CheckCycle.QUARTERLY) == CheckPeriod(start, end)


@pytest.mark.parametrize(
    ("day", "start", "end"),
    [
        (D(2026, 6, 30), D(2026, 1, 1), D(2026, 6, 30)),
        (D(2026, 7, 1), D(2026, 7, 1), D(2026, 12, 31)),
    ],
)
def test_half_is_jan_jun_or_jul_dec(day: dt.date, start: dt.date, end: dt.date) -> None:
    assert period_containing(day, CheckCycle.SEMIANNUAL) == CheckPeriod(start, end)


def test_annual_has_no_calendar_period() -> None:
    with pytest.raises(ValueError, match="annual"):
        period_containing(D(2026, 1, 1), CheckCycle.ANNUAL)
    assert due_periods(CheckCycle.ANNUAL, "UTC", at(2020, 1, 1), at(2030, 1, 1)) == []


def test_keys_round_trip_and_other_ranges_fall_back_to_iso() -> None:
    q = period_containing(D(2026, 5, 1), CheckCycle.QUARTERLY)
    h = period_containing(D(2026, 8, 1), CheckCycle.SEMIANNUAL)
    assert (q.key, h.key) == ("2026 Q2", "2026 H2")
    assert parse_period_key("2026 Q2") == q and parse_period_key("2026 H2") == h
    odd = CheckPeriod(D(2025, 4, 1), D(2026, 3, 31))
    assert odd.key == "2025-04-01/2026-03-31" and parse_period_key(odd.key) == odd
    for bad in ("2026 Q5", "2026-Q1", "2026-02-30/2026-03-01", "2026-03-02/2026-03-01", ""):
        assert parse_period_key(bad) is None


def test_local_date_follows_the_zone() -> None:
    assert local_date(at(2026, 3, 31, 16), "Asia/Seoul") == D(2026, 4, 1)
    assert local_date(at(2026, 3, 31, 16), "UTC") == D(2026, 3, 31)
    assert local_date(dt.datetime(2026, 3, 31, 16), "Asia/Seoul") == D(2026, 4, 1)


def test_due_runs_from_the_period_of_the_first_approval_to_the_last_ended() -> None:
    got = due_periods(CheckCycle.QUARTERLY, "UTC", at(2026, 2, 10), at(2026, 10, 5))
    assert [p.key for p in got] == ["2026 Q1", "2026 Q2", "2026 Q3"]


def test_the_running_period_is_not_due_and_the_last_day_still_counts_as_running() -> None:
    first = at(2026, 2, 10)
    assert due_periods(CheckCycle.QUARTERLY, "UTC", first, at(2026, 3, 31, 23, 59)) == []
    assert [p.key for p in due_periods(CheckCycle.QUARTERLY, "UTC", first, at(2026, 4, 1))] == [
        "2026 Q1"
    ]


def test_nothing_is_due_when_the_approval_is_in_the_future_of_now() -> None:
    assert due_periods(CheckCycle.QUARTERLY, "UTC", at(2026, 8, 1), at(2026, 8, 2)) == []


def test_time_zone_moves_the_start_period() -> None:
    # 2026-03-31 16:00 UTC is already 1 April in Seoul: the first period is Q2, not Q1.
    first = at(2026, 3, 31, 16)
    now = at(2026, 12, 1)
    assert due_periods(CheckCycle.QUARTERLY, "Asia/Seoul", first, now)[0].key == "2026 Q2"
    assert due_periods(CheckCycle.QUARTERLY, "UTC", first, now)[0].key == "2026 Q1"


def test_time_zone_moves_the_end_of_a_period() -> None:
    first = at(2026, 1, 15)
    now = at(2026, 6, 30, 15, 30)  # 1 July 00:30 in Seoul, still 30 June in UTC
    assert [p.key for p in due_periods(CheckCycle.QUARTERLY, "Asia/Seoul", first, now)] == [
        "2026 Q1",
        "2026 Q2",
    ]
    assert [p.key for p in due_periods(CheckCycle.QUARTERLY, "UTC", first, now)] == ["2026 Q1"]


def test_semiannual_periods() -> None:
    got = due_periods(CheckCycle.SEMIANNUAL, "UTC", at(2025, 9, 1), at(2026, 7, 2))
    assert [p.key for p in got] == ["2025 H2", "2026 H1"]


def test_unknown_zone_raises() -> None:
    with pytest.raises(ZoneInfoNotFoundError):
        due_periods(CheckCycle.QUARTERLY, "Mars/Base", at(2026, 1, 1), at(2026, 12, 1))
