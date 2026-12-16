"""Viking Link formulas (01 §6 CASE-2). All v1.

Formulas return numbers and bools only; verdicts belong to judge() (C-03).
Whether an outage is deducted is an input: approval checks live in B-07/D-05.
"""

from decimal import ROUND_HALF_UP, Decimal

from pydantic import BaseModel, model_validator

from covlens.domain.formulas.registry import Values, register, round_display

_HUNDRED = Decimal(100)
_ONE_DECIMAL = Decimal("0.1")


class OutageInput(BaseModel):
    outage_id: str
    outage_mwh: Decimal
    deducted: bool


class AvailabilityInput(BaseModel):
    rated_capacity_mw: Decimal
    hours_in_relevant_year: Decimal  # licence value (8766), never derived from dates
    outages: list[OutageInput]


@register("vl.availability", 1, AvailabilityInput)
def availability(inp: AvailabilityInput) -> tuple[Values, Values]:
    mpa = inp.rated_capacity_mw * inp.hours_in_relevant_year
    sum_io = sum((o.outage_mwh for o in inp.outages if not o.deducted), Decimal(0))
    deducted = sum((o.outage_mwh for o in inp.outages if o.deducted), Decimal(0))
    aa = mpa - sum_io
    ratio = aa / mpa
    intermediates: Values = {
        "max_possible_availability_mwh": mpa,
        "sum_io_mwh": sum_io,
        "deducted_outage_mwh": deducted,
    }
    result: Values = {
        "actual_availability_mwh": aa,
        "availability_ratio": ratio,
        "availability_pct": round_display(ratio * _HUNDRED),
    }
    return intermediates, result


class MarginInput(BaseModel):
    actual_availability_mwh: Decimal
    max_possible_availability_mwh: Decimal
    minimum_ratio: Decimal
    rated_capacity_mw: Decimal


@register("vl.margin_to_min", 1, MarginInput)
def margin_to_min(inp: MarginInput) -> tuple[Values, Values]:
    minimum_mwh = inp.max_possible_availability_mwh * inp.minimum_ratio
    margin = inp.actual_availability_mwh - minimum_mwh
    hours = margin / inp.rated_capacity_mw
    intermediates: Values = {"minimum_availability_mwh": minimum_mwh}
    result: Values = {
        "margin_mwh": margin,
        "full_outage_hours": hours.quantize(_ONE_DECIMAL, rounding=ROUND_HALF_UP),
    }
    return intermediates, result


class TargetGapInput(BaseModel):
    actual_availability_mwh: Decimal
    max_possible_availability_mwh: Decimal
    target_ratio: Decimal | None = None
    target_mwh: Decimal | None = None

    @model_validator(mode="after")
    def _needs_target(self) -> "TargetGapInput":
        if self.target_ratio is None and self.target_mwh is None:
            raise ValueError("target_ratio or target_mwh is required")
        return self


@register("vl.target_gap", 1, TargetGapInput)
def target_gap(inp: TargetGapInput) -> tuple[Values, Values]:
    # The licence states the target as an MWh figure (rounded), so it wins over the ratio
    # to reproduce the dataset's expected values exactly.
    if inp.target_mwh is not None:
        target = inp.target_mwh
    elif inp.target_ratio is not None:
        target = inp.max_possible_availability_mwh * inp.target_ratio
    else:  # unreachable: the validator requires one of them
        raise ValueError("target_ratio or target_mwh is required")
    gap = inp.actual_availability_mwh - target
    intermediates: Values = {"target_mwh": target}
    result: Values = {"gap_mwh": gap, "below_target": gap < 0}
    return intermediates, result


class ModelDeviationInput(BaseModel):
    actual_availability_mwh: Decimal
    max_possible_availability_mwh: Decimal
    model_ratio: Decimal  # Assumptions!C8


@register("vl.model_deviation", 1, ModelDeviationInput)
def model_deviation(inp: ModelDeviationInput) -> tuple[Values, Values]:
    model_mwh = inp.max_possible_availability_mwh * inp.model_ratio
    deviation = inp.actual_availability_mwh - model_mwh
    intermediates: Values = {"model_mwh": model_mwh}
    result: Values = {"model_mwh": model_mwh, "deviation_mwh": deviation}
    return intermediates, result
