"""The draft prompt's Korean names equal labels.ko.json and cover every calc result (I-49 (3))."""

import json
from pathlib import Path

import pytest

from covlens.domain import names_ko
from covlens.domain.formulas import registry

LABELS = json.loads(
    (Path(__file__).parents[3] / "packages/contracts/labels.ko.json").read_text(encoding="utf-8")
)


@pytest.mark.parametrize(
    ("section", "names"),
    [
        ("verdict", names_ko.VERDICT),
        ("reason_code", names_ko.REASON),
        ("decision_action", names_ko.DECISION_ACTION),
        ("hypothesis_outcome", names_ko.HYPOTHESIS_OUTCOME),
        ("evidence_kind", names_ko.EVIDENCE_KIND),
    ],
)
def test_names_equal_the_label_dictionary(section: str, names: dict[str, str]) -> None:
    assert names == LABELS[section]


def test_every_calc_result_key_has_a_name_and_a_meaning() -> None:
    missing = []
    for formula_id, _ in registry._REGISTRY:
        # Result keys are read off the source of each formula function.
        for key in _result_keys(formula_id):
            name, meaning = names_ko.FACT_NAMES.get(f"{formula_id}.{key}", ("", ""))
            if not name or not meaning:
                missing.append(f"{formula_id}.{key}")
    assert missing == []


def _result_keys(formula_id: str) -> list[str]:
    import re
    from inspect import getsource

    fn = next(f for (fid, _), f in registry._REGISTRY.items() if fid == formula_id).fn
    source = getsource(fn)
    keys: list[str] = []
    for block in re.findall(r"result[^=]*=\s*\{([^}]*)\}|return \{\}, \{([^}]*)\}", source):
        for text in block:
            keys += re.findall(r'"([a-z_]+)":', text)
    bools = {"below_target", "late", "reached", "within_limit"}
    return [k for k in dict.fromkeys(keys) if k not in bools]


def test_a_name_never_carries_a_code() -> None:
    for name, _ in names_ko.FACT_NAMES.values():
        assert "_" not in name and "." not in name, name
    for name in names_ko.FORMULA_NAMES.values():
        assert "_" not in name and "." not in name, name
    assert names_ko.fact_name("nope")[0] == "계산값"
    assert names_ko.formula_name("vl.margin_to_min") == "최소 가용량 여유 계산"


def test_factor_names_carry_no_code() -> None:
    for key in ("model_assumption", "residual", "OUT-2025-01"):
        name, meaning = names_ko.factor_name(key)
        assert name and meaning
        assert "_" not in name and "." not in name
    assert names_ko.factor_name("OUT-2025-01")[0] == "정전 OUT-2025-01"
    for name in names_ko.EXTRA_METRIC_NAMES.values():
        assert "_" not in name
