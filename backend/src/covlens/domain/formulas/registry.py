"""Formula registry (03 §4.6: all numbers come from calc(formula_id, inputs)).

A formula is an input model plus a pure function, keyed by (formula_id, version).
Decimal is used throughout so results match the golden values exactly.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from pydantic import BaseModel

Values = dict[str, Decimal | bool | date]
FormulaFn = Callable[[Any], tuple[Values, Values]]

_TWO_PLACES = Decimal("0.01")


class UnknownFormula(KeyError):
    pass


class DuplicateFormula(ValueError):
    pass


class CalcResult(BaseModel):
    """Maps onto a calc_records row (04): formula_id, version, inputs, intermediates, result."""

    formula_id: str
    formula_version: int
    inputs: dict[str, Any]
    intermediates: Values
    result: Values

    @property
    def full_name(self) -> str:
        return f"{self.formula_id}.v{self.formula_version}"


@dataclass(frozen=True)
class Formula:
    formula_id: str
    version: int
    input_model: type[BaseModel]
    fn: FormulaFn

    @property
    def full_name(self) -> str:
        return f"{self.formula_id}.v{self.version}"


_REGISTRY: dict[tuple[str, int], Formula] = {}


def register(
    formula_id: str, version: int, input_model: type[BaseModel]
) -> Callable[[FormulaFn], FormulaFn]:
    def decorator(fn: FormulaFn) -> FormulaFn:
        key = (formula_id, version)
        if key in _REGISTRY:
            raise DuplicateFormula(f"{formula_id}.v{version} is already registered")
        _REGISTRY[key] = Formula(formula_id, version, input_model, fn)
        return fn

    return decorator


def get(formula_id: str, version: int) -> Formula:
    try:
        return _REGISTRY[(formula_id, version)]
    except KeyError:
        raise UnknownFormula(f"{formula_id}.v{version}") from None


def is_registered(formula_id: str, version: int | None = None) -> bool:
    """Whether the formula exists; without a version, any version counts."""
    if version is not None:
        return (formula_id, version) in _REGISTRY
    return any(key[0] == formula_id for key in _REGISTRY)


def calc(formula_id: str, version: int, inputs: Mapping[str, Any]) -> CalcResult:
    formula = get(formula_id, version)
    validated = formula.input_model.model_validate(dict(inputs))
    intermediates, result = formula.fn(validated)
    return CalcResult(
        formula_id=formula_id,
        formula_version=version,
        inputs=validated.model_dump(mode="json"),
        intermediates=intermediates,
        result=result,
    )


def round_display(value: Decimal) -> Decimal:
    """Display rounding (2 places, half up). Callers keep the unrounded value alongside."""
    return value.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)
