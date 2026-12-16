import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from covlens.domain.formulas import CalcResult, calc, get
from covlens.domain.formulas.at import add_months

CASE = json.loads(
    (Path(__file__).parents[1] / "fixtures/cases/case3_atsolar_cod.json").read_text(
        encoding="utf-8"
    )
)
EXPECTED = CASE["expected"]
CONTRACT_COD = EXPECTED["contract_cod"]
AS_OF = CASE["as_of"]
# These two dates exist in the fixture only as prose (clause_checks 7.1(e), 7.1(f)).
TERMINATION_FROM = date(2020, 6, 30)
LATEST_CHANGED_COD = date(2022, 6, 30)


def test_cod_delay_matches_fixture() -> None:
    r = calc(
        "at.cod_delay_days",
        1,
        {"contract_cod": CONTRACT_COD, "actual_cod": EXPECTED["actual_cod"]},
    )
    assert r.result["delay_days"] == EXPECTED["delay_days"]
    assert r.result["late"] is True


def test_cod_delay_early_and_on_time_are_not_late() -> None:
    on_time = calc(
        "at.cod_delay_days", 1, {"contract_cod": CONTRACT_COD, "actual_cod": CONTRACT_COD}
    )
    early = calc("at.cod_delay_days", 1, {"contract_cod": "2019-06-30", "actual_cod": "2019-06-20"})
    assert on_time.result["delay_days"] == 0
    assert on_time.result["late"] is False
    assert early.result["delay_days"] == -10
    assert early.result["late"] is False


def termination(as_of: str) -> CalcResult:
    return calc(
        "at.termination_right_date",
        1,
        {"contract_cod": CONTRACT_COD, "months_after_cod": 12, "as_of": as_of},
    )


def test_termination_right_not_reached_at_case_as_of() -> None:
    r = termination(AS_OF)
    assert r.result["termination_request_from"] == TERMINATION_FROM
    assert r.result["reached"] is False


def test_termination_right_reached_on_and_after_the_date() -> None:
    assert termination("2020-06-29").result["reached"] is False
    assert termination("2020-06-30").result["reached"] is True
    assert termination("2020-07-01").result["reached"] is True


def test_cod_change_limit() -> None:
    r = calc("at.cod_change_limit", 1, {"contract_cod": CONTRACT_COD, "max_years": 3})
    assert r.result["latest_changed_cod"] == LATEST_CHANGED_COD
    assert "within_limit" not in r.result


def test_cod_change_limit_with_as_of() -> None:
    r = calc(
        "at.cod_change_limit",
        1,
        {"contract_cod": CONTRACT_COD, "max_years": 3, "as_of": AS_OF},
    )
    assert r.result["within_limit"] is True


def test_add_months_clamps_to_month_end() -> None:
    assert add_months(date(2019, 1, 31), 1) == date(2019, 2, 28)
    assert add_months(date(2020, 1, 31), 1) == date(2020, 2, 29)
    assert add_months(date(2019, 8, 31), 1) == date(2019, 9, 30)


def test_add_months_leap_day_plus_a_year() -> None:
    assert add_months(date(2020, 2, 29), 12) == date(2021, 2, 28)
    assert add_months(date(2020, 2, 29), 48) == date(2024, 2, 29)


def test_add_months_crosses_year_boundary() -> None:
    assert add_months(date(2019, 11, 15), 3) == date(2020, 2, 15)
    assert add_months(date(2019, 6, 30), 12) == date(2020, 6, 30)


@pytest.mark.parametrize(
    "formula_id", ["at.cod_delay_days", "at.termination_right_date", "at.cod_change_limit"]
)
def test_registered_with_id_and_version(formula_id: str) -> None:
    f = get(formula_id, 1)
    assert f.full_name == f"{formula_id}.v1"


def test_calc_result_is_json_serialisable_with_iso_dates() -> None:
    r = termination(AS_OF)
    dumped = r.model_dump(mode="json")
    json.dumps(dumped)
    assert dumped["formula_id"] == "at.termination_right_date"
    assert dumped["formula_version"] == 1
    assert dumped["result"]["termination_request_from"] == "2020-06-30"
    assert dumped["inputs"]["as_of"] == AS_OF


def test_round_trip_keeps_value_types() -> None:
    # Values is a smart union: "2020-06-30" must stay a date, Decimal and bool must not mix.
    delay = calc(
        "at.cod_delay_days", 1, {"contract_cod": CONTRACT_COD, "actual_cod": EXPECTED["actual_cod"]}
    )
    for r in (delay, termination(AS_OF)):
        back = CalcResult.model_validate(r.model_dump(mode="json"))
        for key, value in r.result.items():
            assert type(back.result[key]) is type(value), key
            assert back.result[key] == value
    mixed = CalcResult(
        formula_id="x",
        formula_version=1,
        inputs={},
        intermediates={},
        result={
            "d": date(2020, 6, 30),
            "n": Decimal("1"),
            "z": Decimal("0"),
            "t": True,
            "f": False,
        },
    )
    back = CalcResult.model_validate(mixed.model_dump(mode="json"))
    assert back.result == mixed.result
    assert {k: type(v) for k, v in back.result.items()} == {
        k: type(v) for k, v in mixed.result.items()
    }
