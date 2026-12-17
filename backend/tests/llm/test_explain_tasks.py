"""E-04: explain and draft schemas, prompts, payloads and code checks. No real API.

Texts are invented mock sentences, not source text.
"""

import datetime as dt
import json
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from anthropic import transform_schema
from pydantic import BaseModel, ValidationError

from covlens.domain.config import load_project
from covlens.domain.types import EvidenceKind, HypothesisOutcome
from covlens.llm import LlmContext, LlmFailed, call
from covlens.llm import schemas as s
from covlens.llm.explain import (
    MAX_CAUSES,
    MAX_DECISIONS,
    MAX_EVIDENCE_CHARS,
    MAX_EVIDENCE_ITEMS,
    MAX_EVIDENCE_REFS,
    MAX_FACTS,
    MAX_TEXT_CHARS,
    CauseInfo,
    DecisionNote,
    DraftIssue,
    EvidenceRef,
    Fact,
    FindingSummary,
    HypothesisResult,
    _number_allowed,
    build_draft_payload,
    build_hypotheses_payload,
    build_questions_payload,
    extract_numbers,
    format_number,
    load_forbidden_phrases,
    validate_draft,
    validate_hypothesis,
    validate_hypothesis_check,
)
from covlens.llm.fake import FAKE_OUTPUTS, FakeReply
from covlens.llm.prep import MetricInfo
from covlens.llm.prompts import load_prompt
from covlens.llm.rules import EvidenceItem

MakeCtx = Callable[..., LlmContext]

METRICS = {"availability_pct"}
RUN_IDS = {"c1", "c2", "calc1"}
FORBIDDEN = load_forbidden_phrases()

HYPOTHESIS: dict[str, Any] = {
    "cause_key": None,
    "statement": "모의: 승인되지 않은 정전이 가용률을 낮췄을 수 있다.",
    "check": {
        "tool": "query_actuals",
        "args": {
            "metric": "availability_pct",
            "period_from": "2025-01-01",
            "period_to": "2025-12-31",
        },
    },
    "evidence_ids": ["c1"],
}
QUESTION: dict[str, Any] = {
    "to_role": "asset_manager",
    "text": "모의: 3월 정전의 승인 기록이 있습니까?",
    "reason": "모의: 정전 가설을 조회로 확인하지 못했다.",
}
DRAFT: dict[str, Any] = {
    "paragraphs": [
        [
            {"sentence": "모의 자료 기준 가용률은 93.1%다.", "evidence_ids": ["calc1"]},
            {"sentence": "기준값은 93.4%이다.", "evidence_ids": ["c1"]},
        ]
    ]
}
GOOD: dict[str, tuple[type[BaseModel], dict[str, Any]]] = {
    "hypotheses": (s.HypothesisSet, {"hypotheses": [HYPOTHESIS]}),
    "questions": (s.QuestionSet, {"questions": [QUESTION]}),
    "draft_paragraphs": (s.DraftParagraphs, DRAFT),
}

FINDING = FindingSummary(
    item_key="availability",
    verdict="caution",
    reason_codes=["MARGIN_LOW"],
    facts=[Fact(label="가용률", value="93.1", unit="%", evidence_id="calc1")],
)


def _hyp(**override: Any) -> s.Hypothesis:
    data = {**HYPOTHESIS, **override}
    return s.Hypothesis.model_validate(data)


def _check(**args: Any) -> s.QueryActualsCheck:
    base = {**HYPOTHESIS["check"]["args"], **args}
    return s.QueryActualsCheck.model_validate({"tool": "query_actuals", "args": base})


def _draft(*sentences: tuple[str, list[str]], paragraphs: int = 1) -> s.DraftParagraphs:
    para = [s.DraftSentence(sentence=t, evidence_ids=ids) for t, ids in sentences]
    return s.DraftParagraphs(paragraphs=[para] * paragraphs)


def _kinds(issues: list[DraftIssue]) -> list[str]:
    return [i.kind for i in issues]


def _validate(
    paragraphs: s.DraftParagraphs,
    allowed: list[Decimal | dt.date] | None = None,
) -> list[DraftIssue]:
    numbers: list[Decimal | dt.date] = (
        [Decimal("93.1"), Decimal("93.4")] if allowed is None else allowed
    )
    return validate_draft(paragraphs, RUN_IDS, numbers, FORBIDDEN)


# --- schemas -----------------------------------------------------------------------------------


def test_check_tool_outside_the_three_is_rejected() -> None:
    for tool in ("get_model_cell", "calc", "fetch_market_prices", "rules_memory", "shell"):
        bad = {**HYPOTHESIS, "check": {"tool": tool, "args": {"evidence_id": "c1"}}}
        with pytest.raises(ValidationError):
            s.Hypothesis.model_validate(bad)


def test_each_of_the_three_tools_validates() -> None:
    checks = [
        HYPOTHESIS["check"],
        {"tool": "search_clauses", "args": {"query": "permitted outage", "k": 3}},
        {"tool": "get_clause", "args": {"evidence_id": "c1"}},
    ]
    for check in checks:
        assert (
            s.Hypothesis.model_validate({**HYPOTHESIS, "check": check}).check.tool == check["tool"]
        )


@pytest.mark.parametrize(
    "check",
    [
        {"tool": "query_actuals", "args": {**HYPOTHESIS["check"]["args"], "input_set_id": "x"}},
        {"tool": "search_clauses", "args": {"query": "q", "project_id": "vl"}},
        {"tool": "get_clause", "args": {"evidence_id": "c1", "clause_no": "7.1"}},
        {"tool": "get_clause", "args": {"metric": "availability_pct"}},  # another tool's argument
        {"tool": "search_clauses", "args": {"query": "q", "filters": {"language": "es"}}},
        {"tool": "query_actuals", "args": {"metric": "availability_pct", "period_from": "x"}},
    ],
)
def test_unknown_or_wrong_arguments_are_rejected_by_the_schema(check: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        s.Hypothesis.model_validate({**HYPOTHESIS, "check": check})


def test_search_k_is_bounded() -> None:
    for k in (0, 11, 1000):
        with pytest.raises(ValidationError):
            s.SearchClausesArgs(query="q", k=k)
    assert s.SearchClausesArgs(query="q").k == 5


def test_hypothesis_does_not_carry_an_outcome_and_set_size_is_1_to_5() -> None:
    assert "outcome" not in s.Hypothesis.model_fields
    with pytest.raises(ValidationError):
        s.Hypothesis.model_validate({**HYPOTHESIS, "outcome": "supported"})
    with pytest.raises(ValidationError):
        s.HypothesisSet(hypotheses=[])
    with pytest.raises(ValidationError):
        s.HypothesisSet.model_validate({"hypotheses": [HYPOTHESIS] * 6})
    assert len(s.HypothesisSet.model_validate({"hypotheses": [HYPOTHESIS] * 5}).hypotheses) == 5


def test_question_role_is_an_enum() -> None:
    with pytest.raises(ValidationError):
        s.Question.model_validate({**QUESTION, "to_role": "reviewer"})
    with pytest.raises(ValidationError):
        s.Question.model_validate({**QUESTION, "reason": ""})


def test_draft_sentence_needs_evidence_ids() -> None:
    with pytest.raises(ValidationError):
        s.DraftSentence(sentence="문장", evidence_ids=[])
    with pytest.raises(ValidationError):
        s.DraftParagraphs(paragraphs=[[]])
    with pytest.raises(ValidationError):
        s.DraftParagraphs(paragraphs=[])


def test_only_the_search_result_count_is_a_numeric_field() -> None:
    # Rule 1: no model-made number may reach a verdict or report. `k` is a bounded result count.
    numeric: set[str] = set()
    for model in (
        s.Hypothesis,
        s.HypothesisSet,
        s.QueryActualsArgs,
        s.SearchClausesArgs,
        s.GetClauseArgs,
        s.ClauseFilterArgs,
        s.Question,
        s.QuestionSet,
        s.DraftSentence,
        s.DraftParagraphs,
    ):
        for name, field in model.model_fields.items():
            if field.annotation in (int, float, Decimal):
                numeric.add(f"{model.__name__}.{name}")
    assert numeric == {"SearchClausesArgs.k"}


@pytest.mark.parametrize("task", sorted(GOOD))
def test_schemas_convert_for_structured_output(task: str) -> None:
    schema, _ = GOOD[task]
    assert transform_schema(schema)  # the SDK accepts the union and constraints


# --- through call() ----------------------------------------------------------------------------


@pytest.mark.parametrize("task", sorted(GOOD))
async def test_round_trip_with_fake_reply(
    task: str, make_ctx: MakeCtx, fake: Any, log: Any
) -> None:
    schema, data = GOOD[task]
    fake.queue(task, FakeReply(output=data))
    out = await call(task, build_questions_payload(FINDING, []), ctx=make_ctx())
    assert isinstance(out, schema)
    assert out.model_dump(mode="json") == schema.model_validate(data).model_dump(mode="json")
    assert [r.outcome for r in log.records] == ["ok"]


async def test_tool_outside_the_three_fails_through_call(
    make_ctx: MakeCtx, fake: Any, log: Any
) -> None:
    bad = {"hypotheses": [{**HYPOTHESIS, "check": {"tool": "calc", "args": {}}}]}
    fake.queue("hypotheses", FakeReply(output=bad))
    with pytest.raises(LlmFailed):
        await call("hypotheses", build_questions_payload(FINDING, []), ctx=make_ctx())
    assert [r.outcome for r in log.records] == ["invalid_output"]


@pytest.mark.parametrize("task", sorted(GOOD))
async def test_extra_field_is_rejected(task: str, make_ctx: MakeCtx, fake: Any, log: Any) -> None:
    _, data = GOOD[task]
    key = next(iter(data))
    fake.queue(task, FakeReply(output={**data, "confidence": 0.9, key: data[key]}))
    with pytest.raises(LlmFailed):
        await call(task, build_questions_payload(FINDING, []), ctx=make_ctx())


def test_fake_outputs_validate_and_pass_the_code_checks() -> None:
    for schema in (s.HypothesisSet, s.QuestionSet, s.DraftParagraphs):
        assert schema.model_validate(FAKE_OUTPUTS[schema].model_dump()) == FAKE_OUTPUTS[schema]
    hypotheses = FAKE_OUTPUTS[s.HypothesisSet]
    assert isinstance(hypotheses, s.HypothesisSet)
    for h in hypotheses.hypotheses:
        assert validate_hypothesis(h, METRICS, {"c1"}, set()) == []
    draft = FAKE_OUTPUTS[s.DraftParagraphs]
    assert isinstance(draft, s.DraftParagraphs)
    assert validate_draft(draft, {"c1"}, [Decimal("93.4")], FORBIDDEN) == []


# --- hypothesis meaning checks -----------------------------------------------------------------


def test_good_hypothesis_passes() -> None:
    assert validate_hypothesis(_hyp(), METRICS, {"c1"}, set()) == []


def test_unknown_metric_key() -> None:
    issues = validate_hypothesis_check(_check(metric="made_up"), METRICS, {"c1"})
    assert [(i.code, i.detail) for i in issues] == [("unknown_metric", "made_up")]


def test_period_order() -> None:
    issues = validate_hypothesis_check(
        _check(period_from="2025-12-31", period_to="2025-01-01"), METRICS, {"c1"}
    )
    assert [i.code for i in issues] == ["period_reversed"]
    same_day = _check(period_from="2025-03-01", period_to="2025-03-01")
    assert validate_hypothesis_check(same_day, METRICS, set()) == []


def test_get_clause_needs_an_evidence_id_of_this_run() -> None:
    check = s.GetClauseCheck(tool="get_clause", args=s.GetClauseArgs(evidence_id="zz"))
    issues = validate_hypothesis_check(check, METRICS, {"c1"})
    assert [(i.code, i.detail) for i in issues] == [("unknown_evidence_id", "zz")]
    assert validate_hypothesis_check(check, METRICS, {"zz"}) == []


def test_search_clauses_has_nothing_more_to_check() -> None:
    check = s.SearchClausesCheck(tool="search_clauses", args=s.SearchClausesArgs(query="q"))
    assert validate_hypothesis_check(check, METRICS, set()) == []


def test_hypothesis_evidence_and_cause_key_are_checked() -> None:
    issues = validate_hypothesis(
        _hyp(evidence_ids=["c1", "zz"], cause_key="nope"), METRICS, {"c1"}, {"outage"}
    )
    assert [(i.code, i.detail) for i in issues] == [
        ("unknown_evidence_id", "zz"),
        ("unknown_cause_key", "nope"),
    ]
    assert validate_hypothesis(_hyp(cause_key="outage"), METRICS, {"c1"}, {"outage"}) == []


def test_project_metrics_satisfy_the_check() -> None:
    keys = {m.key for m in load_project("vl").metrics}
    assert validate_hypothesis(_hyp(), keys, {"c1"}, set()) == []


# --- draft checks ------------------------------------------------------------------------------


def test_good_draft_passes() -> None:
    draft = _draft(
        ("모의 자료 기준 가용률은 93.1%다.", ["calc1"]),
        ("기준값은 93.4%이다.", ["c1"]),
    )
    assert _validate(draft) == []


def test_missing_evidence_ids_are_found_even_when_schema_is_bypassed() -> None:
    sentence = s.DraftSentence.model_construct(sentence="문장이다.", evidence_ids=[])
    draft = s.DraftParagraphs.model_construct(paragraphs=[[sentence]])
    assert _kinds(_validate(draft)) == ["missing_evidence"]


def test_unknown_evidence_id() -> None:
    issues = _validate(_draft(("문장이다.", ["c1", "zz"])))
    assert [(i.kind, i.detail, i.paragraph, i.sentence) for i in issues] == [
        ("unknown_evidence", "zz", 0, 0)
    ]


def test_number_that_differs_from_calc_is_found() -> None:
    issues = _validate(_draft(("가용률은 94.2%다.", ["calc1"])))
    assert [(i.kind, i.detail) for i in issues] == [("number_mismatch", "94.2%")]


def test_rounding_to_the_shown_digits_is_allowed() -> None:
    allowed: list[Decimal | dt.date] = [Decimal("93.1234")]
    for text in ("가용률은 93.12%다.", "가용률은 93.1%다.", "가용률은 93%다.", "값은 93.1234다."):
        assert _validate(_draft((text, ["calc1"])), allowed) == [], text
    # one digit more than the code's value rounds to a different number
    assert _kinds(_validate(_draft(("가용률은 93.13%다.", ["calc1"])), allowed)) == [
        "number_mismatch"
    ]
    # half-up: 0.125 shows as 0.13
    half: list[Decimal | dt.date] = [Decimal("0.125")]
    assert _validate(_draft(("값은 0.13이다.", ["calc1"])), half) == []
    assert _kinds(_validate(_draft(("값은 0.12이다.", ["calc1"])), half)) == ["number_mismatch"]


def test_ratio_from_calc_may_be_written_as_percent() -> None:
    allowed: list[Decimal | dt.date] = [Decimal("0.934")]
    assert _validate(_draft(("기준값은 93.4%다.", ["c1"])), allowed) == []
    assert _kinds(_validate(_draft(("기준값은 0.934다.", ["c1"])), allowed)) == []
    assert _kinds(_validate(_draft(("기준값은 93.4다.", ["c1"])), allowed)) == ["number_mismatch"]


def test_thousands_separators_are_read_as_one_number() -> None:
    allowed: list[Decimal | dt.date] = [Decimal("1400")]
    assert _validate(_draft(("정전은 1,400 MWh다.", ["calc1"])), allowed) == []


def test_dates_are_checked_against_allowed_dates() -> None:
    allowed: list[Decimal | dt.date] = [dt.date(2025, 3, 1)]
    assert _validate(_draft(("정전은 2025-03-01에 시작했다.", ["c1"])), allowed) == []
    assert _validate(_draft(("정전은 2025년 3월 1일에 시작했다.", ["c1"])), allowed) == []
    issues = _validate(_draft(("정전은 2025-03-02에 시작했다.", ["c1"])), allowed)
    assert [(i.kind, i.detail) for i in issues] == [("date_mismatch", "2025-03-02")]


def test_clause_references_and_period_labels_are_not_loose_numbers() -> None:
    text = "SC4와 제10.1조, cláusula 7.1(d)에 따르면 2025년 3분기 기준이다."
    assert extract_numbers(text) == ([], [])
    assert _validate(_draft((text, ["c1"])), []) == []


def test_extract_numbers_separates_dates_and_percents() -> None:
    found_dates, numbers = extract_numbers("2025-03-01에 93.4%와 12일")
    assert found_dates == [dt.date(2025, 3, 1)]
    assert numbers == [("93.4", True), ("12", False)]


def test_forbidden_phrases_are_found_even_with_odd_spacing() -> None:
    for text in ("이는 위반 확정이다.", "이는 위 반확정이다.", "이 건은 계약 위반이다."):
        assert _kinds(_validate(_draft((text, ["c1"])))) == ["forbidden_phrase"], text
    assert _validate(_draft(("위반이 의심되며 최종 판단은 검토자가 한다.", ["c1"]))) == []


def test_forbidden_phrase_list_comes_from_the_yaml() -> None:
    assert {"위반 확정", "계약 위반이다"} <= set(load_forbidden_phrases())


def test_a_draft_without_a_mock_marker_passes() -> None:
    # D-32: the source of the input (mock or real) no longer changes what a draft must say.
    draft = _draft(("가용률은 93.1%다.", ["c1"]))
    assert _validate(draft) == []


def test_every_failure_is_reported_not_just_the_first() -> None:
    draft = _draft(("위반 확정이며 가용률은 50%다.", ["zz"]))
    assert set(_kinds(_validate(draft))) == {
        "unknown_evidence",
        "number_mismatch",
        "forbidden_phrase",
    }


# --- payloads ----------------------------------------------------------------------------------


def _long(n: int) -> str:
    return "가" * n


def test_hypotheses_payload_caps_everything_and_puts_fixed_context_first() -> None:
    evidence = [EvidenceItem(evidence_id=f"c{i}", text=_long(5000)) for i in range(20)]
    causes = [CauseInfo(key=f"k{i}", name_ko="원인") for i in range(100)]
    finding = FINDING.model_copy(update={"facts": [Fact(label="x", value="1") for _ in range(100)]})
    payload = build_hypotheses_payload(
        finding,
        [Fact(label="f", value="1")] * 100,
        causes,
        evidence,
        metrics=[MetricInfo(key="availability_pct", name_ko="가용률", unit="ratio")],
    )
    body = json.loads(payload.input)
    assert len(body["evidence"]) == MAX_EVIDENCE_ITEMS
    assert all(len(e["text"]) <= MAX_EVIDENCE_CHARS for e in body["evidence"])
    assert len(body["finding"]["facts"]) == MAX_FACTS
    assert len(body["factor_breakdown"]) == MAX_FACTS
    assert payload.fixed_context is not None
    assert "availability_pct" in payload.fixed_context
    assert payload.fixed_context.count('"key": "k') == MAX_CAUSES
    assert "evidence" not in payload.fixed_context


def test_questions_payload_keeps_only_open_hypotheses() -> None:
    results = [
        HypothesisResult(statement="가설 A", outcome=HypothesisOutcome.SUPPORTED),
        HypothesisResult(statement="가설 B", outcome=HypothesisOutcome.NO_EVIDENCE),
        HypothesisResult(statement=_long(1000), outcome=HypothesisOutcome.UNCERTAIN),
        HypothesisResult(statement="가설 D", outcome=HypothesisOutcome.REFUTED),
    ]
    body = json.loads(build_questions_payload(FINDING, results).input)
    assert [h["outcome"] for h in body["open_hypotheses"]] == [
        "근거 없음",
        "불확실",
    ]  # D-06: names, not codes
    assert len(body["open_hypotheses"][1]["statement"]) <= MAX_TEXT_CHARS


def test_draft_payload_has_ids_and_labels_not_texts() -> None:
    refs = [
        EvidenceRef(evidence_id=f"e{i}", kind=EvidenceKind.CLAUSE, label=_long(500))
        for i in range(100)
    ]
    decisions = [DecisionNote(item_key="a", decision="approve", reason=_long(900))] * 50
    payload = build_draft_payload(
        FINDING,
        [HypothesisResult(statement="가설", outcome=HypothesisOutcome.SUPPORTED)],
        refs,
        decisions,
    )
    body = json.loads(payload.input)
    assert len(body["decisions"]) == MAX_DECISIONS
    assert all(len(d["reason"]) <= MAX_TEXT_CHARS for d in body["decisions"])
    assert payload.fixed_context is not None
    assert payload.fixed_context.count('"evidence_id"') == MAX_EVIDENCE_REFS
    assert "text" not in json.loads(payload.fixed_context.split("\n", 1)[1])[0]
    assert body["finding"]["facts"][0]["value"] == "93.1"  # the code's string, untouched


def test_draft_payload_without_decisions_still_works() -> None:
    body = json.loads(build_draft_payload(FINDING, [], []).input)
    assert body["decisions"] == [] and body["hypotheses"] == []


# --- prompts -----------------------------------------------------------------------------------

TASKS = sorted(GOOD)


@pytest.mark.parametrize("task", TASKS)
def test_explain_prompts_are_real_not_placeholders(task: str) -> None:
    text = load_prompt(f"{task}.md").text
    assert "Placeholder" not in text
    assert len(text) > 300


def test_hypotheses_prompt_limits_the_tools_and_forbids_conclusions() -> None:
    text = load_prompt("hypotheses.md").text
    for needle in ("query_actuals", "search_clauses", "get_clause", "세 가지 중 하나만"):
        assert needle in text
    for banned in ("get_model_cell", "calc`", "fetch_market_prices"):
        assert banned not in text
    assert "결과를 단정하지 않는다" in text
    assert "숫자를 새로 계산하지 않는다" in text
    assert "`outcome`)는 출력에 넣지 않는다" in text


@pytest.mark.parametrize("task", TASKS)
def test_prompts_forbid_new_numbers_and_legal_conclusions(task: str) -> None:
    text = load_prompt(f"{task}.md").text
    assert "새로 계산하지 않" in text
    assert "위반 확정" in text and "계약 위반이다" in text
    assert "is_mock" not in text  # D-32: no mock marker instruction


def test_questions_prompt_names_roles_and_no_sending() -> None:
    text = load_prompt("questions.md").text
    assert "asset_manager" in text and "om_contractor" in text
    assert "발송하지 않" in text


def test_draft_prompt_demands_evidence_and_input_numbers_only() -> None:
    text = load_prompt("draft_paragraphs.md").text
    for needle in (
        "근거를 1개 이상",
        "evidence_refs",
        "`facts`에 있는 값만 그대로 인용",
    ):
        assert needle in text


@pytest.mark.parametrize("task", TASKS)
def test_prompts_do_not_embed_documents_or_model_values(task: str) -> None:
    text = load_prompt(f"{task}.md").text
    assert len(text) < 6000
    assert "셀 값" not in text and "시트" not in text


def test_item_ids_are_skipped_but_a_unit_joined_to_a_number_is_not() -> None:
    _, numbers = extract_numbers("OUT-2025-02 정전, 발전량 MWh-9,817,920")
    assert [n for n, _ in numbers] == ["9,817,920"]


# --- D-06: names, not codes, in the hypothesis and question input -------------------------------


def _named_finding_for_draft() -> FindingSummary:
    return FindingSummary(
        item_key="availability_target",
        verdict="caution",
        reason_codes=["MATERIAL_DEVIATION"],
        facts=[
            Fact(label="vl.availability.actual_availability_mwh", value="10641400", unit="MWh"),
            Fact(label="vl.model_deviation.model_mwh", value="11658780.00", unit="MWh"),
            Fact(label="vl.model_deviation.deviation_mwh", value="-1017380", unit="MWh"),
        ],
    )


def _named_payload() -> tuple[dict[str, Any], str]:
    payload = build_hypotheses_payload(
        _named_finding_for_draft(),
        [
            Fact(label="model_assumption", value="613620.0", unit="MWh"),
            Fact(label="OUT-2025-01", value="-455000.0", unit="MWh"),
            Fact(label="residual", value="0.0", unit="MWh"),
        ],
        [],
        [],
    )
    return json.loads(payload.input), payload.input


def test_hypotheses_input_has_no_english_keys() -> None:
    body, raw = _named_payload()
    for key in (
        "actual_availability_mwh",
        "model_mwh",
        "deviation_mwh",
        "model_assumption",
        "availability_target",
        "MATERIAL_DEVIATION",
        "caution",
        "vl.",
    ):
        assert key not in raw, key
    assert "item_key" not in body["finding"] and "reason_codes" not in body["finding"]
    assert body["finding"]["verdict"] == "주의"
    assert body["finding"]["reasons"] == ["모델 대비 중요 괴리"]
    assert body["finding"]["facts"][0]["name"] == "실제 가용량"
    assert [f["name"] for f in body["factor_breakdown"]] == [
        "모델이 가정한 정전분",
        "정전 OUT-2025-01",
        "설명되지 않은 괴리",
    ]


def test_numbers_in_the_input_have_thousands_separators_and_keep_their_value() -> None:
    body, _ = _named_payload()
    values = [f["value"] for f in body["finding"]["facts"]]
    assert values == ["10,641,400", "11,658,780", "-1,017,380"]
    assert body["factor_breakdown"][0]["value"] == "613,620"
    for shown, code in zip(values, ("10641400", "11658780.00", "-1017380"), strict=True):
        found = extract_numbers(f"값은 {shown} MWh다")[1]
        assert len(found) == 1
        assert _number_allowed(found[0][0].lstrip("-"), False, [abs(Decimal(code))])
    assert format_number("0.934") == "0.934" and format_number("2025-04-01") == "2025-04-01"
    assert format_number("86.710") == "86.71" and format_number("-0.50") == "-0.5"


def test_draft_input_numbers_are_grouped_like_the_hypothesis_input() -> None:
    body, _ = _named_payload()
    draft = json.loads(build_draft_payload(_named_finding_for_draft(), [], []).input)
    assert [f["value"] for f in draft["finding"]["facts"]] == [
        f["value"] for f in body["finding"]["facts"]
    ]


def test_question_input_has_no_english_keys() -> None:
    finding = FindingSummary(
        item_key="availability_target",
        verdict="suspected_breach",
        reason_codes=["BELOW_TARGET"],
        unexplained=True,
        facts=[Fact(label="vl.target_gap.gap_mwh", value="-1017380", unit="MWh")],
    )
    results = [HypothesisResult(statement="가설", outcome=HypothesisOutcome.NO_EVIDENCE)]
    raw = build_questions_payload(finding, results).input
    for key in (
        "gap_mwh",
        "availability_target",
        "BELOW_TARGET",
        "suspected_breach",
        "no_evidence",
    ):
        assert key not in raw, key
    body = json.loads(raw)
    assert body["open_hypotheses"][0]["outcome"] == "근거 없음"
    assert body["finding"]["facts"][0]["value"] == "-1,017,380"


def test_prior_feedback_is_added_only_when_given() -> None:
    plain = json.loads(build_hypotheses_payload(FINDING, [], [], []).input)
    again = json.loads(
        build_hypotheses_payload(
            FINDING, [], [], [], prior_feedback=["hypothesis 1: code_token"]
        ).input
    )
    assert "prior_feedback" not in plain and again["prior_feedback"]


def test_hypothesis_prompts_tell_the_model_to_use_names() -> None:
    for task in ("hypotheses", "questions"):
        text = load_prompt(f"{task}.md").text
        assert "한국어 이름" in text and "영문 키" in text
    assert "천 단위 쉼표" in load_prompt("hypotheses.md").text
