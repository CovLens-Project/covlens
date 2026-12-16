"""CASE-1~3 golden tests (01_REQUIREMENTS §6, task C-05).

The skeleton only checks that the fixtures are present and carry the expected numbers, so the
later tasks (C-01..C-05) have a fixed target. They replace the xfail markers below one by one.
"""

import json
from pathlib import Path

import pytest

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


@pytest.mark.xfail(reason="C-01: availability formula not implemented yet", strict=True)
def test_case2_availability_86_71_percent() -> None:
    raise NotImplementedError


@pytest.mark.xfail(reason="C-02: COD delay formula not implemented yet", strict=True)
def test_case3_cod_delay_152_days() -> None:
    raise NotImplementedError
