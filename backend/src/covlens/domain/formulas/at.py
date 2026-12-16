"""AT Solar COD formulas (01 §6 CASE-3). All v1.

Formulas return dates, day counts and bools only; verdicts belong to judge() (C-03).
Whether a change agreement exists is an input fact, not part of these formulas.
"""

import calendar
from datetime import date
from decimal import Decimal

from pydantic import BaseModel

from covlens.domain.formulas.registry import Values, register


def add_months(d: date, months: int) -> date:
    """Calendar month addition; the day is clamped to the target month's last day."""
    index = d.year * 12 + (d.month - 1) + months
    year, month = divmod(index, 12)
    month += 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


class CodDelayInput(BaseModel):
    contract_cod: date
    actual_cod: date


@register("at.cod_delay_days", 1, CodDelayInput)
def cod_delay_days(inp: CodDelayInput) -> tuple[Values, Values]:
    delay = (inp.actual_cod - inp.contract_cod).days
    return {}, {"delay_days": Decimal(delay), "late": delay > 0}


class TerminationRightInput(BaseModel):
    contract_cod: date
    months_after_cod: int  # contract value (12), kept as an input
    as_of: date


@register("at.termination_right_date", 1, TerminationRightInput)
def termination_right_date(inp: TerminationRightInput) -> tuple[Values, Values]:
    request_from = add_months(inp.contract_cod, inp.months_after_cod)
    return {}, {
        "termination_request_from": request_from,
        "reached": inp.as_of >= request_from,
    }


class CodChangeLimitInput(BaseModel):
    contract_cod: date
    max_years: int  # contract value (3), kept as an input
    as_of: date | None = None


@register("at.cod_change_limit", 1, CodChangeLimitInput)
def cod_change_limit(inp: CodChangeLimitInput) -> tuple[Values, Values]:
    latest = add_months(inp.contract_cod, inp.max_years * 12)
    result: Values = {"latest_changed_cod": latest}
    if inp.as_of is not None:
        result["within_limit"] = inp.as_of <= latest
    return {}, result
