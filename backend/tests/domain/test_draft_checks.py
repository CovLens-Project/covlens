"""D-08: stored draft shapes (pure; the checks themselves are tested in graph/test_publish.py)."""

import pytest
from pydantic import ValidationError

from covlens.domain.draft_checks import (
    DraftSections,
    find_code_tokens,
    make_issue,
    to_validation,
)


def test_validation_passes_only_without_issues() -> None:
    assert to_validation([]).model_dump() == {"passed": True, "issues": []}
    result = to_validation([make_issue("forbidden_phrase", 0, 1, "위반 확정")])
    assert result.passed is False and result.issues[0].message


def test_sections_reject_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        DraftSections.model_validate({"basis_hash": "h", "paragraphs": [], "extra": 1})


# --- I-49 (3): codes and keys are not allowed in a sentence --------------------------------------


@pytest.mark.parametrize(
    ("sentence", "tokens"),
    [
        ("판정은 caution이다.", ["caution"]),
        ("판정은 undeterminable로 둔다.", ["undeterminable"]),
        (
            "사유는 INTERPRETATION_UNRESOLVED와 RULE_REJECTED이다.",
            ["INTERPRETATION_UNRESOLVED", "RULE_REJECTED"],
        ),
        ("산식 vl.margin_to_min의 결과이다.", ["vl.margin_to_min"]),
        ("산식 at.cod_delay_days를 썼다.", ["at.cod_delay_days"]),
        ("기준은 rule.threshold.value이다.", ["rule.threshold.value"]),
        ("지연은 delay_days이다.", ["delay_days"]),
        ("항목 completion_obligation이다.", ["completion_obligation"]),
        ("판정이 (normal)로 적혔다.", ["normal"]),
    ],
)
def test_codes_and_keys_in_a_sentence_are_found(sentence: str, tokens: list[str]) -> None:
    assert find_code_tokens(sentence) == tokens


@pytest.mark.parametrize(
    "sentence",
    [
        "계약 cláusula 10.1(k)에 따라 가용량은 9,817,920MWh이다.",
        "정전 OUT-2025-03과 VL-10은 사람 확인 대상이다.",
        "2022-06-30까지 COD를 변경할 수 있다. Q1 PPA 기준이다.",
        "condiciones de operación normal según la cláusula 7.1(f).",
        "판정은 주의이고 사유는 해석 미확정이다. 버전은 v1.2이다.",
    ],
)
def test_normal_tokens_are_not_blocked(sentence: str) -> None:
    assert find_code_tokens(sentence) == []


def test_code_token_has_a_message_and_a_korean_label() -> None:
    assert make_issue("code_token", 0, 1, "caution").message


# --- D-08 fix: evidence labels and file names are not codes --------------------------------------

_TITLES = [
    "MOCK_PPA_Contract_ES.pdf",
    "Contract_Name_v2",
    "Capacity_Test_2025.xlsx",
    "ES_PPA_2024",
    "Power_Purchase",
    "MWh_per_day",
]


@pytest.mark.parametrize("title", _TITLES)
def test_a_document_title_that_is_an_evidence_label_is_not_blocked(title: str) -> None:
    sentence = f"근거는 {title}의 조항이다."
    assert find_code_tokens(sentence, [title]) == []


@pytest.mark.parametrize("title", _TITLES)
def test_names_that_are_not_known_keys_pass_even_without_a_label(title: str) -> None:
    assert find_code_tokens(f"근거는 {title}의 조항이다.") == []


def test_a_label_does_not_let_a_known_key_through_elsewhere() -> None:
    assert find_code_tokens("지연은 delay_days이다.", ["MOCK_PPA_Contract_ES.pdf"]) == [
        "delay_days"
    ]


def test_known_keys_are_blocked() -> None:
    sentence = "delay_days와 availability_minimum과 completion_obligation을 본다."
    assert find_code_tokens(sentence) == [
        "delay_days",
        "availability_minimum",
        "completion_obligation",
    ]


def test_dotted_file_names_are_not_formula_paths() -> None:
    assert find_code_tokens("자료 at.pdf와 vl.xlsx를 봤다.") == []
