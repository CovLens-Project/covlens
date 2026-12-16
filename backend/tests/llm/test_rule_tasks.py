"""E-03: rule extraction schemas, prompts, payloads and code checks. No real API.

Clause texts below are invented sentences that imitate the shape of the CASE-2 availability
clause; they are not source text.
"""

import json
from collections.abc import Callable
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from covlens.domain.config import load_project
from covlens.llm import LlmContext, LlmFailed, call
from covlens.llm import schemas as s
from covlens.llm.backend import LlmPayload
from covlens.llm.fake import FAKE_OUTPUTS, FakeReply
from covlens.llm.prep import MAX_DEFINITION_CHARS, TRUNCATION_MARK, MetricInfo
from covlens.llm.prompts import load_prompt
from covlens.llm.rules import (
    MAX_EVIDENCE_CHARS,
    MAX_EVIDENCE_ITEMS,
    EvidenceItem,
    RuleValidationError,
    SlotInfo,
    build_compare_interpretations_payload,
    build_extract_rule_payload,
    validate_rule_draft,
)

MakeCtx = Callable[..., LlmContext]

MOCK_CLAUSE = (
    "MOCK clause SC4. The Interconnector Availability shall be not less than 93.4% "
    "in each Regulatory Year, excluding Permitted Outages."
)
EVIDENCE = {"c1": MOCK_CLAUSE, "c2": "MOCK definitions. Permitted Outage means planned work."}
FORMULAS = {"vl.availability", "vl.margin_to_min"}
METRICS = {"availability_pct"}

DRAFT: dict[str, Any] = {
    "slot_key": "availability_target",
    "metric": "availability_pct",
    "comparator": ">=",
    "threshold": {"value": "93.4", "unit": "%"},
    "period": "regulatory_year",
    "deductions": [{"label": "permitted_outage", "description": "허용 정전은 제외한다."}],
    "consequence": "기준 미달 시 수입 감액 대상이 된다.",
    "formula_id": "vl.availability",
    "input_refs": ["availability_pct"],
    "quote": "shall be not less than 93.4% in each Regulatory Year",
    "evidence_ids": ["c1"],
    "ambiguous": False,
    "ambiguity_note": "",
}

INTERP: dict[str, Any] = {
    "label": "정전 제외 해석",
    "description": "허용 정전을 분모에서 뺀다.",
    "metric": "availability_pct",
    "comparator": ">=",
    "threshold": {"value": "93.4", "unit": "%"},
    "deductions": [],
    "formula_id": "vl.availability",
    "evidence_ids": ["c1"],
}

GOOD: dict[str, tuple[type[BaseModel], dict[str, Any]]] = {
    "extract_rule": (s.RuleDraft, DRAFT),
    "extract_rule_escalated": (s.RuleDraft, DRAFT),
    "compare_interpretations": (
        s.InterpretationSet,
        {"interpretations": [INTERP, {**INTERP, "label": "정전 포함 해석"}]},
    ),
}


def _payload() -> LlmPayload:
    return build_extract_rule_payload(
        SlotInfo(slot_key="availability_target", clause_type="interconnector_availability"),
        [EvidenceItem(evidence_id="c1", text=MOCK_CLAUSE)],
    )


def _check(draft: dict[str, Any], **kw: Any) -> list[RuleValidationError]:
    evidence = kw.pop("evidence", EVIDENCE)
    return validate_rule_draft(s.RuleDraft.model_validate(draft), evidence, FORMULAS, METRICS)


def _codes(errors: list[RuleValidationError]) -> list[str]:
    return [e.code for e in errors]


# --- schemas through call() ------------------------------------------------------------------


@pytest.mark.parametrize("task", sorted(GOOD))
async def test_round_trip_with_fake_reply(
    task: str, make_ctx: MakeCtx, fake: Any, log: Any
) -> None:
    schema, data = GOOD[task]
    fake.queue(task, FakeReply(output=data))
    out = await call(task, _payload(), ctx=make_ctx())
    assert isinstance(out, schema)
    assert out.model_dump(mode="json") == schema.model_validate(data).model_dump(mode="json")
    assert [r.outcome for r in log.records] == ["ok"]


@pytest.mark.parametrize("task", sorted(GOOD))
async def test_extra_field_is_rejected(task: str, make_ctx: MakeCtx, fake: Any, log: Any) -> None:
    _, data = GOOD[task]
    fake.queue(task, FakeReply(output={**data, "confidence": 0.93}))
    with pytest.raises(LlmFailed):
        await call(task, _payload(), ctx=make_ctx())
    assert [r.outcome for r in log.records] == ["invalid_output"]


async def test_empty_evidence_ids_is_rejected(make_ctx: MakeCtx, fake: Any, log: Any) -> None:
    fake.queue("extract_rule", FakeReply(output={**DRAFT, "evidence_ids": []}))
    with pytest.raises(LlmFailed):
        await call("extract_rule", _payload(), ctx=make_ctx())
    assert [r.outcome for r in log.records] == ["invalid_output"]


def test_interpretation_evidence_and_count_are_required() -> None:
    with pytest.raises(ValidationError):
        s.Interpretation.model_validate({**INTERP, "evidence_ids": []})
    with pytest.raises(ValidationError):
        s.InterpretationSet.model_validate({"interpretations": [INTERP]})


def test_comparator_is_an_enum() -> None:
    with pytest.raises(ValidationError):
        s.RuleDraft.model_validate({**DRAFT, "comparator": "approximately"})


def test_only_threshold_carries_model_written_numbers() -> None:
    # Rule 1: no confidence or score fields. Threshold is the one documented exception and
    # code verifies it against the quote.
    for model in (s.RuleDraft, s.Interpretation, s.Threshold, s.Deduction):
        for name, field in model.model_fields.items():
            assert field.annotation not in (int, float), f"{model.__name__}.{name}"
    assert set(s.Threshold.model_fields) == {"value", "upper", "unit"}


def test_fake_outputs_validate_and_pass_the_code_check() -> None:
    for schema in (s.RuleDraft, s.InterpretationSet):
        assert schema.model_validate(FAKE_OUTPUTS[schema].model_dump()) == FAKE_OUTPUTS[schema]
    fake_draft = FAKE_OUTPUTS[s.RuleDraft]
    assert isinstance(fake_draft, s.RuleDraft)
    assert "mock" in fake_draft.quote.lower()
    errors = validate_rule_draft(fake_draft, {"c1": fake_draft.quote}, FORMULAS, METRICS)
    assert errors == []


# --- code validation (03 §4.5) ---------------------------------------------------------------


def test_correct_draft_passes() -> None:
    assert _check(DRAFT) == []


def test_quote_may_differ_in_whitespace_only() -> None:
    assert (
        _check({**DRAFT, "quote": "shall  be not less\nthan 93.4%\tin each Regulatory Year"}) == []
    )


def test_quote_not_in_evidence() -> None:
    errors = _check({**DRAFT, "quote": "shall be at least 93.4% in each Regulatory Year"})
    assert _codes(errors) == ["quote_not_in_evidence"]


def test_quote_must_be_in_a_cited_evidence_not_just_any() -> None:
    assert _codes(_check({**DRAFT, "evidence_ids": ["c2"]})) == ["quote_not_in_evidence"]


def test_threshold_not_in_quote() -> None:
    errors = _check({**DRAFT, "threshold": {"value": "95", "unit": "%"}})
    assert _codes(errors) == ["threshold_not_in_quote"]
    assert errors[0].detail == "95"


def test_threshold_with_percent_sign_is_read_as_the_number() -> None:
    assert _check({**DRAFT, "threshold": {"value": "93.4%", "unit": "%"}}) == []


def test_threshold_upper_is_checked_too() -> None:
    errors = _check(
        {**DRAFT, "comparator": "between", "threshold": {"value": "93.4", "upper": "99"}}
    )
    assert [(e.code, e.field) for e in errors] == [("threshold_not_in_quote", "threshold.upper")]


def test_threshold_accepts_spanish_thousands_notation() -> None:
    evidence = {"c1": "El límite es de 1.400 MW en total."}
    draft = {**DRAFT, "quote": "1.400 MW", "threshold": {"value": "1400", "unit": "MW"}}
    assert _check(draft, evidence=evidence) == []
    draft = {**DRAFT, "quote": "1.400 MW", "threshold": {"value": "1,400", "unit": "MW"}}
    assert _check(draft, evidence=evidence) == []
    draft = {**DRAFT, "quote": "1.400 MW", "threshold": {"value": "1.4", "unit": "MW"}}
    assert _codes(_check(draft, evidence=evidence)) == ["threshold_not_in_quote"]


def test_threshold_date_and_word_forms() -> None:
    evidence = {"c1": "La fecha COD será el 30 de junio de 2019 o doce meses después."}
    by_date = {
        **DRAFT,
        "comparator": "by_date",
        "quote": "el 30 de junio de 2019",
        "threshold": {"value": "2019-06-30"},
    }
    assert _check(by_date, evidence=evidence) == []
    wrong = {**by_date, "threshold": {"value": "2019-06-29"}}
    assert _codes(_check(wrong, evidence=evidence)) == ["threshold_not_in_quote"]
    words = {**DRAFT, "quote": "doce meses después", "threshold": {"value": "doce meses"}}
    assert _check(words, evidence=evidence) == []


def test_unknown_formula_id() -> None:
    errors = _check({**DRAFT, "formula_id": "vl.made_up"})
    assert _codes(errors) == ["unknown_formula"]
    assert _check({**DRAFT, "formula_id": None}) == []
    assert _check({**DRAFT, "formula_id": "vl.availability.v1"}) == []


def test_unknown_metric_and_input_ref() -> None:
    errors = _check({**DRAFT, "metric": "made_up", "input_refs": ["availability_pct", "x_pct"]})
    assert sorted(_codes(errors)) == ["unknown_input_ref", "unknown_metric"]
    assert {e.detail for e in errors} == {"made_up", "x_pct"}


def test_unknown_evidence_id() -> None:
    errors = _check({**DRAFT, "evidence_ids": ["zz"]})
    assert _codes(errors) == ["unknown_evidence_id"]
    assert errors[0].detail == "zz"


def test_unknown_evidence_id_next_to_a_good_one_keeps_the_good_quote() -> None:
    assert _codes(_check({**DRAFT, "evidence_ids": ["c1", "zz"]})) == ["unknown_evidence_id"]


def test_ambiguous_needs_a_note() -> None:
    assert _codes(_check({**DRAFT, "ambiguous": True})) == ["missing_ambiguity_note"]
    assert (
        _check({**DRAFT, "ambiguous": True, "ambiguity_note": "정전 처리가 두 가지로 읽힌다."})
        == []
    )


def test_every_failure_is_reported_not_just_the_first() -> None:
    errors = _check(
        {
            **DRAFT,
            "quote": "not in the text",
            "formula_id": "nope",
            "metric": "nope",
            "ambiguous": True,
        }
    )
    assert set(_codes(errors)) == {
        "quote_not_in_evidence",
        "unknown_formula",
        "unknown_metric",
        "missing_ambiguity_note",
    }


def test_registered_formulas_and_project_metrics_satisfy_the_check() -> None:
    # Keep the test inputs honest: the ids used above exist in the real registry and config.
    from covlens.domain.formulas import registry

    assert registry.get("vl.availability", 1)
    assert "availability_pct" in {m.key for m in load_project("vl").metrics}


# --- payload (Q-04) --------------------------------------------------------------------------


def test_payload_clips_evidence_and_caps_the_count() -> None:
    long_text = "word " * 2000
    bundle = [
        EvidenceItem(evidence_id=f"c{i}", text=long_text) for i in range(MAX_EVIDENCE_ITEMS + 5)
    ]
    payload = build_extract_rule_payload(
        SlotInfo(slot_key="availability_target", clause_type="interconnector_availability"), bundle
    )
    body = json.loads(payload.input)
    assert len(body["evidence"]) == MAX_EVIDENCE_ITEMS
    for row in body["evidence"]:
        assert len(row["text"]) <= MAX_EVIDENCE_CHARS
        assert row["text"].endswith(TRUNCATION_MARK)
    assert len(payload.input) < 20 * MAX_EVIDENCE_CHARS


def test_payload_puts_fixed_context_first_and_carries_feedback() -> None:
    errors = [RuleValidationError(code="quote_not_in_evidence", field="quote")]
    payload = build_extract_rule_payload(
        SlotInfo(slot_key="availability_target", clause_type="interconnector_availability"),
        [EvidenceItem(evidence_id="c1", text=MOCK_CLAUSE, label="SC4")],
        {"Permitted Outage": "x" * 1000},
        ["이전 반려: 정전 처리 확인"],
        errors,
        metrics=[MetricInfo("availability_pct", "가용률", "ratio")],
        formula_ids=FORMULAS,
    )
    assert payload.fixed_context is not None
    assert "availability_pct" in payload.fixed_context
    assert "vl.availability" in payload.fixed_context
    assert "c1" not in payload.fixed_context  # evidence stays out of the cacheable prefix
    body = json.loads(payload.input)
    assert body["prior_feedback"] == ["이전 반려: 정전 처리 확인"]
    assert body["validation_errors"][0]["code"] == "quote_not_in_evidence"
    assert len(body["defined_terms"]["Permitted Outage"]) <= MAX_DEFINITION_CHARS


def test_payload_without_feedback_has_no_feedback_keys() -> None:
    body = json.loads(_payload().input)
    assert "prior_feedback" not in body and "validation_errors" not in body


def test_compare_payload_uses_the_same_bundle() -> None:
    slot = SlotInfo(slot_key="availability_target", clause_type="interconnector_availability")
    bundle = [EvidenceItem(evidence_id="c1", text=MOCK_CLAUSE)]
    assert (
        build_compare_interpretations_payload(slot, bundle).input
        == build_extract_rule_payload(slot, bundle).input
    )


# --- prompts ---------------------------------------------------------------------------------


@pytest.mark.parametrize("task", sorted(GOOD))
def test_rule_prompts_are_real_not_placeholders(task: str) -> None:
    text = load_prompt(f"{task}.md").text
    assert "Placeholder" not in text
    assert len(text) > 300


@pytest.mark.parametrize("task", ["extract_rule", "extract_rule_escalated"])
def test_extract_prompts_demand_verbatim_quote_and_forbid_outside_info(task: str) -> None:
    text = load_prompt(f"{task}.md").text
    for needle in (
        "글자 그대로 복사",
        "근거 묶음 밖의 정보를 쓰지 않는다",
        "ambiguous",
        "ambiguity_note",
    ):
        assert needle in text
    assert "계산하지 않고" in text  # numbers are copied from the quote only


def test_escalated_prompt_stresses_two_readings() -> None:
    text = load_prompt("extract_rule_escalated.md").text
    assert "두 해석이 가능하면" in text


def test_compare_prompt_lists_readings_without_choosing() -> None:
    text = load_prompt("compare_interpretations.md").text
    for needle in (
        "2개 이상",
        "근거 묶음 밖의 정보를 쓰지 않는다",
        "권하지 않는다",
        "evidence_ids",
    ):
        assert needle in text


@pytest.mark.parametrize("task", sorted(GOOD))
def test_prompts_do_not_embed_documents_or_model_values(task: str) -> None:
    text = load_prompt(f"{task}.md").text
    assert len(text) < 6000
    assert "셀 값" not in text and "시트" not in text
