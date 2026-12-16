"""CASE-1~3 golden tests (01_REQUIREMENTS §6, task C-05).

The skeleton only checks that the fixtures are present and carry the expected numbers, so the
later tasks (C-01..C-05) have a fixed target. They replace the xfail markers below one by one.
"""

import json
from decimal import Decimal
from pathlib import Path

from covlens.domain.formulas import calc

FIXTURES = Path(__file__).parents[1] / "fixtures" / "cases"


def load(name: str) -> dict:  # type: ignore[type-arg]
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_case2_fixture_has_expected_inputs() -> None:
    case = load("case2_viking_availability.json")
    assert case["case_id"] == "CASE-2"
    assert case["as_of"] == "2025-12-31"
    assert case["inputs"]["fin_model"]["cell"] == "Assumptions!C8"


def test_case3_fixture_present() -> None:
    assert load("case3_atsolar_cod.json")["case_id"] == "CASE-3"


def test_case2_availability_86_71_percent() -> None:
    case = load("case2_viking_availability.json")
    params = case["licence_parameters"]
    deducted = {t["outage_id"] for t in case["expected"]["treatment"] if t["deducted"]}
    av = calc(
        "vl.availability",
        1,
        {
            "rated_capacity_mw": params["rated_capacity_mw"],
            "hours_in_relevant_year": params["hours_per_relevant_year"],
            "outages": [
                {
                    "outage_id": o["outage_id"],
                    "outage_mwh": o["outage_mwh"],
                    "deducted": o["outage_id"] in deducted,
                }
                for o in case["outages"]
            ],
        },
    )
    margin = calc(
        "vl.margin_to_min",
        1,
        {
            "actual_availability_mwh": av.result["actual_availability_mwh"],
            "max_possible_availability_mwh": av.intermediates["max_possible_availability_mwh"],
            "minimum_ratio": "0.80",
            "rated_capacity_mw": params["rated_capacity_mw"],
        },
    )
    assert av.result["availability_pct"] == Decimal("86.71")
    assert margin.result["margin_mwh"] == 823480


def test_case3_cod_delay_152_days() -> None:
    case = load("case3_atsolar_cod.json")
    expected = case["expected"]
    r = calc(
        "at.cod_delay_days",
        1,
        {"contract_cod": expected["contract_cod"], "actual_cod": expected["actual_cod"]},
    )
    assert r.result["delay_days"] == 152
    assert r.result["delay_days"] == expected["delay_days"]
