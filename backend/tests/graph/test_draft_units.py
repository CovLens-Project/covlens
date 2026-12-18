"""Units the draft prompt gets next to each number (I-53): "588.2시간", "152일", "95%"."""

import uuid
from typing import Any

from covlens.db.models import CalcRecord, Finding
from covlens.graph.draft_core import _collect, unit_of_name, unit_word


def _finding(**blocks: Any) -> Finding:
    return Finding(
        id=uuid.uuid4(),
        run_id=uuid.uuid4(),
        input_set_id=uuid.uuid4(),
        item_key="k",
        stage=1,
        verdict="caution",
        reason_codes=[],
        flags=[],
        evidence=[],
        **blocks,
    )


def _record(formula_id: str, results: dict[str, Any]) -> CalcRecord:
    return CalcRecord(
        finding_id=uuid.uuid4(),
        formula_id=formula_id,
        formula_version="1",
        inputs={},
        intermediates={},
        result={"results": results},
    )


def _units(facts: list[Any]) -> dict[str, str]:
    return {f.label: f.unit for f in facts}


def test_calc_results_take_their_unit_from_the_name() -> None:
    assert unit_of_name("vl.margin_to_min.full_outage_hours") == "시간"
    assert unit_of_name("at.cod_delay_days.delay_days") == "일"
    assert unit_of_name("vl.availability.availability_pct") == "%"
    assert unit_of_name("vl.margin_to_min.margin_mwh") == "MWh"
    assert unit_of_name("vl.availability.availability_ratio") == ""


def test_stored_unit_codes_read_as_korean_words() -> None:
    assert unit_word("days") == "일"
    assert unit_word("MWh") == "MWh"
    assert unit_word(None) == ""


def test_availability_item_values_are_percentages_and_the_margin_keeps_mwh() -> None:
    finding = _finding(
        compliance={
            "value": 86.71,
            "threshold": 80.0,
            "margin": {"unit": "MWh", "value": 823480.0},
        },
        consistency={"result": "mismatch", "model_value": 95.0, "contract_value": 93.4},
        deviation={"unit": "MWh", "value": -1017380.0, "material": False},
    )
    records = [
        _record("vl.availability", {"availability_pct": "86.71", "availability_ratio": "0.8671"}),
        _record("vl.margin_to_min", {"margin_mwh": "823480.00", "full_outage_hours": "588.2"}),
    ]
    units = _units(_collect(finding, records, None)[0])
    assert units["vl.margin_to_min.full_outage_hours"] == "시간"
    assert units["compliance.value"] == "%"
    assert units["compliance.threshold"] == "%"
    assert units["compliance.margin.value"] == "MWh"
    assert units["consistency.model_value"] == "%"
    assert units["consistency.contract_value"] == "%"
    assert units["deviation.value"] == "MWh"
    assert units["vl.availability.availability_ratio"] == ""


def test_cod_delay_item_is_counted_in_days() -> None:
    finding = _finding(
        compliance={"value": 152.0, "threshold": 0.0, "margin": {"unit": "days", "value": -152.0}}
    )
    records = [_record("at.cod_delay_days", {"late": True, "delay_days": "152"})]
    units = _units(_collect(finding, records, None)[0])
    assert units["at.cod_delay_days.delay_days"] == "일"
    assert units["compliance.value"] == "일"
    assert units["compliance.threshold"] == "일"
    assert units["compliance.margin.value"] == "일"


def test_no_unit_is_guessed_without_evidence() -> None:
    finding = _finding(compliance={"value": 3.0, "threshold": 5.0})
    units = _units(_collect(finding, [], None)[0])
    assert units["compliance.value"] == ""
