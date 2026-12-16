import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from covlens.domain.formulas import (
    CalcResult,
    DuplicateFormula,
    UnknownFormula,
    calc,
    get,
    register,
)

CASE = json.loads(
    (Path(__file__).parents[1] / "fixtures/cases/case2_viking_availability.json").read_text(
        encoding="utf-8"
    )
)
PARAMS = CASE["licence_parameters"]
EXPECTED = CASE["expected"]
DEDUCTED_IN_CASE = {t["outage_id"] for t in EXPECTED["treatment"] if t["deducted"]}


def availability_inputs(deducted_ids: set[str]) -> dict[str, Any]:
    return {
        "rated_capacity_mw": PARAMS["rated_capacity_mw"],
        "hours_in_relevant_year": PARAMS["hours_per_relevant_year"],
        "outages": [
            {
                "outage_id": o["outage_id"],
                "outage_mwh": o["outage_mwh"],
                "deducted": o["outage_id"] in deducted_ids,
            }
            for o in CASE["outages"]
        ],
    }


def run_all(deducted_ids: set[str]) -> dict[str, CalcResult]:
    av = calc("vl.availability", 1, availability_inputs(deducted_ids))
    base = {
        "actual_availability_mwh": av.result["actual_availability_mwh"],
        "max_possible_availability_mwh": av.intermediates["max_possible_availability_mwh"],
    }
    return {
        "av": av,
        "margin": calc(
            "vl.margin_to_min",
            1,
            {
                **base,
                "minimum_ratio": Decimal(str(PARAMS["minimum_availability_target_pct"])) / 100,
                "rated_capacity_mw": PARAMS["rated_capacity_mw"],
            },
        ),
        "target": calc(
            "vl.target_gap", 1, {**base, "target_mwh": PARAMS["availability_target_mwh"]}
        ),
        "model": calc(
            "vl.model_deviation",
            1,
            {**base, "model_ratio": CASE["inputs"]["fin_model"]["value"]},
        ),
    }


def test_case2_matches_expected() -> None:
    exp = EXPECTED["result_as_computed"]
    r = run_all(DEDUCTED_IN_CASE)
    assert (
        r["av"].intermediates["max_possible_availability_mwh"]
        == PARAMS["max_possible_availability_mwh"]
    )
    assert r["av"].intermediates["sum_io_mwh"] == exp["sum_io_mwh"]
    assert r["av"].result["actual_availability_mwh"] == exp["actual_availability_mwh"]
    assert r["av"].result["availability_pct"] == Decimal(str(exp["availability_pct_of_mpa"]))
    assert r["margin"].result["margin_mwh"] == exp["headroom_to_MAT_mwh"]
    assert r["margin"].result["full_outage_hours"] == Decimal(
        str(exp["headroom_full_outage_hours"])
    )
    dev = EXPECTED["three_way"]["deviation"]
    assert r["model"].result["model_mwh"] == dev["model_mwh"]
    assert r["model"].result["deviation_mwh"] == dev["gap_mwh"]


def test_case2_without_out02_approval() -> None:
    exp = EXPECTED["sensitivities"]["if_OUT_02_approval_missing"]
    r = run_all(set())
    assert r["av"].intermediates["sum_io_mwh"] == exp["sum_io_mwh"] == EXPECTED["total_outage_mwh"]
    assert r["av"].result["actual_availability_mwh"] == exp["actual_availability_mwh"]
    assert r["av"].result["availability_pct"] == Decimal(str(exp["availability_pct_of_mpa"]))
    assert r["margin"].result["margin_mwh"] == exp["headroom_to_MAT_mwh"]
    assert r["margin"].result["full_outage_hours"] == Decimal(
        str(exp["headroom_full_outage_hours"])
    )


def test_unrounded_ratio_kept_next_to_display_value() -> None:
    av = run_all(DEDUCTED_IN_CASE)["av"]
    assert av.result["availability_ratio"] != av.result["availability_pct"] / 100
    assert round(float(av.result["availability_ratio"]) * 100, 2) == 86.71


def test_target_gap_below_target() -> None:
    r = run_all(DEDUCTED_IN_CASE)["target"]
    assert r.result["below_target"] is True
    assert r.result["gap_mwh"] == Decimal(10641400 - PARAMS["availability_target_mwh"])


def test_target_gap_by_ratio_and_validation() -> None:
    r = calc(
        "vl.target_gap",
        1,
        {
            "actual_availability_mwh": 100,
            "max_possible_availability_mwh": 100,
            "target_ratio": "0.9",
        },
    )
    assert r.result == {"gap_mwh": Decimal(10), "below_target": False}
    with pytest.raises(ValueError):
        calc(
            "vl.target_gap",
            1,
            {"actual_availability_mwh": 1, "max_possible_availability_mwh": 1},
        )


@pytest.mark.parametrize(
    "formula_id",
    ["vl.availability", "vl.margin_to_min", "vl.target_gap", "vl.model_deviation"],
)
def test_each_formula_has_id_and_version(formula_id: str) -> None:
    f = get(formula_id, 1)
    assert (f.formula_id, f.version) == (formula_id, 1)
    assert f.full_name == f"{formula_id}.v1"


def test_unknown_formula_raises() -> None:
    with pytest.raises(UnknownFormula):
        get("vl.availability", 99)
    with pytest.raises(UnknownFormula):
        calc("vl.nope", 1, {})


def test_duplicate_registration_raises() -> None:
    class Empty(BaseModel):
        pass

    with pytest.raises(DuplicateFormula):
        register("vl.availability", 1, Empty)(lambda _inp: ({}, {}))


def test_calc_result_keeps_inputs_and_serializes() -> None:
    inputs = availability_inputs(DEDUCTED_IN_CASE)
    r = calc("vl.availability", 1, inputs)
    assert r.inputs["rated_capacity_mw"] == "1400"
    assert [o["outage_id"] for o in r.inputs["outages"]] == [
        o["outage_id"] for o in CASE["outages"]
    ]
    assert r.intermediates["sum_io_mwh"] == 1631000
    dumped = r.model_dump(mode="json")
    assert json.loads(json.dumps(dumped)) == dumped
    assert dumped["formula_id"] == "vl.availability"
    assert dumped["formula_version"] == 1
    assert r.full_name == "vl.availability.v1"


def test_same_input_same_output() -> None:
    inputs = availability_inputs(DEDUCTED_IN_CASE)
    assert calc("vl.availability", 1, inputs) == calc("vl.availability", 1, inputs)
