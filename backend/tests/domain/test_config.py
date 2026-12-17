import re
from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from covlens.domain import config
from covlens.domain.config import (
    ConfigError,
    ProjectConfig,
    load_clause_types,
    load_clause_types_from,
    load_project,
    load_project_from,
)
from covlens.domain.types import DocumentRole

_DOMAIN = Path(config.__file__).parent
_SECTION_KEYS = {
    "slots",
    "slots_version",
    "required_inputs",
    "metrics",
    "formulas",
    "alert_policy",
    "factor_tree",
    "cause_dictionary",
    "clause_patterns",
}
_ALWAYS = {
    "termination_event",
    "event_of_default",
    "reporting_obligation",
    "change_in_law",
    "cure_period",
}


@pytest.fixture(autouse=True)
def _fresh_cache() -> None:
    config.clear_caches()


def _raw(code: str) -> dict[str, object]:
    return yaml.safe_load((_DOMAIN / "projects" / f"{code}.yaml").read_text(encoding="utf-8"))


def _load_dict(tmp_path: Path, data: dict[str, object]) -> ProjectConfig:
    path = tmp_path / "p.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return load_project_from(path, load_clause_types())


@pytest.mark.parametrize("code", ["vl", "at"])
def test_project_loads_with_all_section_keys(code: str) -> None:
    raw = _raw(code)
    assert raw.keys() >= _SECTION_KEYS
    assert load_project(code).code == code


def test_market_indicators_only_for_vl() -> None:
    assert load_project("vl").market_indicators == ["MID", "SYSTEM_PRICE"]
    assert "market_indicators" not in _raw("at")
    assert load_project("at").market_indicators is None


def test_clause_types_eleven_plus_not_applicable() -> None:
    types = load_clause_types()
    assert len(types.types) == 12
    assert types.keys[-1] == "not_applicable"
    assert [t.name_ko for t in types.types][:11] == [
        "준공 의무",
        "배당 조건",
        "송전망 제약",
        "송전선 가용률",
        "생산 부족",
        "계약 가격",
        "해지 사유",
        "기한이익상실 사유",
        "보고 의무·기한",
        "법 변경 조항",
        "치유 기간",
    ]
    assert types.types[-1].name_ko == "해당 없음"


def test_always_extract_is_exactly_the_five() -> None:
    assert set(load_clause_types().always_extract) == _ALWAYS


def test_alert_policy_values_follow_d23() -> None:
    vl = load_project("vl").alert_policy
    assert (vl.mock, vl.margin_caution_ratio, vl.material_deviation_ratio) == (
        True,
        Decimal("0.05"),
        Decimal("0.10"),
    )
    at = load_project("at").alert_policy
    assert at.margin_caution_ratio is None
    assert at.material_deviation_ratio is None


def test_slots_use_known_clause_types() -> None:
    known = set(load_clause_types().keys)
    for code in ("vl", "at"):
        assert all(s.clause_type in known for s in load_project(code).slots)


@pytest.mark.parametrize("code", ["vl", "at"])
def test_mock_defaults_are_gone(code: str, tmp_path: Path) -> None:
    # D-32: rules come from human approval only, so a project file has no default values.
    assert "mock_defaults" not in _raw(code)
    data = _raw(code)
    data["mock_defaults"] = []
    with pytest.raises(ValidationError):
        _load_dict(tmp_path, data)


def test_unknown_key_rejected(tmp_path: Path) -> None:
    data = _raw("vl")
    data["surprise"] = 1
    with pytest.raises(ValidationError):
        _load_dict(tmp_path, data)


def test_missing_key_rejected(tmp_path: Path) -> None:
    data = _raw("vl")
    del data["formulas"]
    with pytest.raises(ValidationError):
        _load_dict(tmp_path, data)


def test_unknown_clause_type_rejected(tmp_path: Path) -> None:
    data = _raw("vl")
    data["slots"][0]["clause_type"] = "nonsense"  # type: ignore[index]
    with pytest.raises(ConfigError):
        _load_dict(tmp_path, data)


def test_formula_prefix_mismatch_rejected(tmp_path: Path) -> None:
    data = _raw("vl")
    data["formulas"]["availability_mwh"] = "at.availability"  # type: ignore[index]
    with pytest.raises(ValidationError):
        _load_dict(tmp_path, data)


def test_malformed_formula_id_rejected(tmp_path: Path) -> None:
    data = _raw("vl")
    data["formulas"]["availability_mwh"] = "availability"  # type: ignore[index]
    with pytest.raises(ValidationError):
        _load_dict(tmp_path, data)


def test_unknown_role_rejected(tmp_path: Path) -> None:
    data = _raw("vl")
    data["required_inputs"] = {"availability": ["license", "spreadsheet"]}
    with pytest.raises(ValidationError):
        _load_dict(tmp_path, data)


def test_bad_regex_rejected(tmp_path: Path) -> None:
    data = _raw("vl")
    data["clause_patterns"][0]["regex"] = "(unclosed"  # type: ignore[index]
    with pytest.raises(ValidationError):
        _load_dict(tmp_path, data)


def test_unknown_clause_types_file_key_rejected(tmp_path: Path) -> None:
    path = tmp_path / "t.yaml"
    path.write_text("types:\n  - {key: a, name_ko: b, always_extract: false, extra: 1}\n")
    with pytest.raises(ValidationError):
        load_clause_types_from(path)


def test_unknown_project_code() -> None:
    with pytest.raises(ConfigError):
        load_project("zz")


def test_alert_policy_version_changes_only_with_alert_policy(tmp_path: Path) -> None:
    base = _raw("vl")
    base_version = _load_dict(tmp_path, base).alert_policy_version
    assert re.fullmatch(r"[0-9a-f]{12}", base_version)

    other = _raw("vl")
    other["slots_version"] = 99
    other["metrics"][0]["unit"] = "percent"  # type: ignore[index]
    assert _load_dict(tmp_path, other).alert_policy_version == base_version

    changed = _raw("vl")
    changed["alert_policy"]["margin_caution_ratio"] = 0.06  # type: ignore[index]
    assert _load_dict(tmp_path, changed).alert_policy_version != base_version


def test_alert_policy_versions_differ_between_projects() -> None:
    assert load_project("vl").alert_policy_version != load_project("at").alert_policy_version


def _matches(code: str, text: str) -> bool:
    return any(p.compiled.fullmatch(text) for p in load_project(code).clause_patterns)


@pytest.mark.parametrize("text", ["SC4", "paragraph 18", "Clause 7.1(d)", "Condition 3"])
def test_vl_clause_patterns_match_english_labels(text: str) -> None:
    assert _matches("vl", text)


@pytest.mark.parametrize(
    "text",
    ["cláusula 10.1(k)", "cláusula10.1(k)", "Cláusula 18", "7.1(d)", "Artículo 5", "Anexo III"],
)
def test_at_clause_patterns_match_spanish_labels(text: str) -> None:
    assert _matches("at", text)


def test_clause_patterns_reject_plain_prose() -> None:
    assert not _matches("vl", "the licensee shall")
    assert not _matches("at", "el contratista")


@pytest.mark.parametrize(
    ("section", "key", "value"),
    [
        ("alert_policy", "margin_caution_ratio", 5),
        ("alert_policy", "material_deviation_ratio", -0.1),
    ],
)
def test_alert_ratio_out_of_range_rejected(
    tmp_path: Path, section: str, key: str, value: float
) -> None:
    raw = _raw("vl")
    raw[section][key] = value  # type: ignore[index]
    with pytest.raises((ConfigError, ValidationError)):
        _load_dict(tmp_path, raw)


def test_residual_threshold_ratio_out_of_range_rejected(tmp_path: Path) -> None:
    raw = _raw("vl")
    raw["factor_tree"][0]["residual_threshold_ratio"] = 10  # type: ignore[index]
    with pytest.raises((ConfigError, ValidationError)):
        _load_dict(tmp_path, raw)


def test_generic_profile_loads_with_shared_number_patterns() -> None:
    generic = load_project("generic")
    assert generic.code == "generic"
    assert generic.slots == [] and generic.metrics == [] and generic.formulas == {}
    assert generic.definition_patterns == []
    names = {(p.lang, p.name) for p in generic.clause_patterns}
    for lang in ("en", "es"):
        assert {
            (lang, n) for n in ("subclause", "numbered_title", "clause_number", "sub_item")
        } <= names


@pytest.mark.parametrize("text", ["7.1", "7.1(d)", "12.10"])
def test_generic_matches_numbered_subclauses(text: str) -> None:
    assert _matches("generic", text)


def test_generic_has_no_document_specific_words() -> None:
    # Named clause words (Clause, cláusula, Anexo, SC) belong to reviewed profiles only.
    for pattern in load_project("generic").clause_patterns:
        assert not re.search(r"[A-Za-z]{3,}", pattern.regex.replace("\\", ""))


def test_patterns_for_uses_the_role_profile_and_falls_back_to_default() -> None:
    for code in ("vl", "at"):
        project = load_project(code)
        assert project.patterns_for(DocumentRole.REFERENCE) is project.clause_profiles["outline"]
        assert project.patterns_for("reference") is project.clause_profiles["outline"]
        assert project.patterns_for(DocumentRole.CONTRACT) is project.clause_patterns
        assert project.patterns_for(DocumentRole.LICENSE) is project.clause_patterns


def test_project_without_profiles_uses_default_for_every_role() -> None:
    project = load_project("vl").model_copy(update={"clause_profiles": {}, "role_profiles": {}})
    assert project.patterns_for(DocumentRole.REFERENCE) is project.clause_patterns


def test_unknown_profile_name_rejected(tmp_path: Path) -> None:
    data = _raw("vl")
    data["role_profiles"] = {"reference": "missing"}
    with pytest.raises(ValidationError, match="unknown clause profile"):
        _load_dict(tmp_path, data)


def test_unknown_role_in_role_profiles_rejected(tmp_path: Path) -> None:
    data = _raw("vl")
    data["role_profiles"] = {"spreadsheet": "outline"}
    with pytest.raises(ValidationError):
        _load_dict(tmp_path, data)


def test_profile_parent_must_exist_in_the_same_profile(tmp_path: Path) -> None:
    data = _raw("vl")
    # "special_condition" exists in the default set but not inside the outline profile
    data["clause_profiles"]["outline"][-1]["parent"] = ["special_condition"]  # type: ignore[index]
    with pytest.raises(ValidationError, match="unknown parent"):
        _load_dict(tmp_path, data)


def test_profile_regex_must_compile(tmp_path: Path) -> None:
    data = _raw("at")
    data["clause_profiles"]["outline"][0]["regex"] = "(unclosed"  # type: ignore[index]
    with pytest.raises(ValidationError):
        _load_dict(tmp_path, data)


def test_slot_formula_key_must_exist(tmp_path: Path) -> None:
    data = _raw("vl")
    data["slots"][0]["expected_formula"] = "no_such_formula"  # type: ignore[index]
    with pytest.raises(ValueError, match="unknown formula key"):
        _load_dict(tmp_path, data)


def test_model_assumption_metric_must_be_a_metric_with_a_deviation_formula(
    tmp_path: Path,
) -> None:
    data = _raw("vl")
    data["model_assumption_metrics"] = ["no_such_metric"]
    with pytest.raises(ValueError, match="unknown metric"):
        _load_dict(tmp_path, data)
    data = _raw("vl")
    del data["formulas"]["model_deviation"]  # type: ignore[attr-defined]
    with pytest.raises(ValueError, match="model_deviation"):
        _load_dict(tmp_path, data)


def test_cod_subitems_are_configured_for_at_only() -> None:
    at = load_project("at")
    assert [(s.key, s.needs_role) for s in at.subitems["cod"]] == [
        ("delay_cause", DocumentRole.NOTICE),
        ("signed_original", DocumentRole.SIGNED_TERMS),
    ]
    assert load_project("vl").subitems == {}
    assert load_project("generic").subitems == {}


def test_subitems_of_an_unknown_item_or_role_are_rejected(tmp_path: Path) -> None:
    raw = _raw("at")
    for bad in (
        {"nope": [{"key": "k", "needs_role": "notice"}]},
        {"cod": [{"key": "k", "needs_role": "no_such_role"}]},
        {"cod": [{"key": "k", "needs_role": "notice"}, {"key": "k", "needs_role": "notice"}]},
    ):
        with pytest.raises(ValidationError):
            _load_dict(tmp_path, {**raw, "subitems": bad})
