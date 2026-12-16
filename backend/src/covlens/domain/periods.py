"""Check periods of an asset and the periods that are due (D-35).

Pure: the caller passes the clock. Quarterly assets use calendar quarters and semiannual assets
the halves Jan-Jun and Jul-Dec. Annual follows the contract year, whose start is stored
nowhere yet, so annual assets have no computed periods.
"""

import calendar
import datetime as dt
import re
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from covlens.domain.types import CheckCycle

_QUARTER = re.compile(r"^(\d{4}) Q([1-4])$")
_HALF = re.compile(r"^(\d{4}) H([12])$")
_RANGE = re.compile(r"^(\d{4}-\d{2}-\d{2})/(\d{4}-\d{2}-\d{2})$")
_MONTHS = {CheckCycle.QUARTERLY: 3, CheckCycle.SEMIANNUAL: 6}


@dataclass(frozen=True, order=True)
class CheckPeriod:
    start: dt.date
    end: dt.date

    @property
    def key(self) -> str:
        """`YYYY Qn`, `YYYY H1|H2`, or `start/end` (ISO) for a range that is neither."""
        for months, letter in ((3, "Q"), (6, "H")):
            if self.end == _end_of(self.start, months) and (self.start.month - 1) % months == 0:
                return f"{self.start.year} {letter}{(self.start.month - 1) // months + 1}"
        return f"{self.start.isoformat()}/{self.end.isoformat()}"


def _end_of(start: dt.date, months: int) -> dt.date:
    index = start.month - 1 + months - 1
    year, month = start.year + index // 12, index % 12 + 1
    return dt.date(year, month, calendar.monthrange(year, month)[1])


def period_containing(day: dt.date, cycle: CheckCycle) -> CheckPeriod:
    months = _MONTHS.get(cycle)
    if months is None:
        raise ValueError(f"no calendar period for cycle {cycle.value}")
    start = dt.date(day.year, (day.month - 1) // months * months + 1, 1)
    return CheckPeriod(start, _end_of(start, months))


def parse_period_key(key: str) -> CheckPeriod | None:
    """Inverse of `CheckPeriod.key`; None when the text has none of the three forms."""
    if m := _QUARTER.match(key):
        return CheckPeriod(*_span(int(m[1]), (int(m[2]) - 1) * 3 + 1, 3))
    if m := _HALF.match(key):
        return CheckPeriod(*_span(int(m[1]), (int(m[2]) - 1) * 6 + 1, 6))
    if m := _RANGE.match(key):
        try:
            start, end = dt.date.fromisoformat(m[1]), dt.date.fromisoformat(m[2])
        except ValueError:
            return None
        return CheckPeriod(start, end) if start <= end else None
    return None


def _span(year: int, month: int, months: int) -> tuple[dt.date, dt.date]:
    start = dt.date(year, month, 1)
    return start, _end_of(start, months)


def local_date(at: dt.datetime, tz: str) -> dt.date:
    """Calendar date of an aware instant in the asset's time zone (naive input is UTC)."""
    if at.tzinfo is None:
        at = at.replace(tzinfo=dt.UTC)
    return at.astimezone(ZoneInfo(tz)).date()


def due_periods(
    cycle: CheckCycle, tz: str, first_approved_at: dt.datetime, now: dt.datetime
) -> list[CheckPeriod]:
    """Periods from the one holding the first rule approval up to the last one that has ended.

    A period has ended once the asset's local date is past its last day.
    """
    if cycle not in _MONTHS:
        return []
    today = local_date(now, tz)
    period = period_containing(local_date(first_approved_at, tz), cycle)
    out: list[CheckPeriod] = []
    while period.end < today:
        out.append(period)
        period = period_containing(period.end + dt.timedelta(days=1), cycle)
    return out
