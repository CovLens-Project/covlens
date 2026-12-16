"""E-02: prep-stage schemas, payload builders and the translation check. No real API."""

import json
from collections.abc import Callable
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from covlens.domain.config import load_clause_types
from covlens.llm import LlmContext, LlmFailed, call
from covlens.llm import schemas as s
from covlens.llm.fake import FakeReply
from covlens.llm.glossary import GlossaryEntry, load_glossary
from covlens.llm.prep import (
    BATCH_SIZE,
    MAX_CLAUSE_CHARS,
    ClauseText,
    MetricInfo,
    XrefInput,
    build_classify_payloads,
    build_mapping_payload,
    build_translate_payloads,
    build_xref_payload,
    invalid_mapping_choices,
    unknown_clause_ids,
    unknown_ref_ids,
)
from covlens.llm.prompts import load_prompt
from covlens.llm.translation_check import check_translation

MakeCtx = Callable[..., LlmContext]

# --- schema round trips through call() -------------------------------------------------------

GOOD: dict[str, tuple[type[BaseModel], dict[str, Any]]] = {
    "classify_clauses": (
        s.ClauseLabels,
        {"labels": [{"clause_id": "c1", "label": "cure_period", "confidence": "medium"}]},
    ),
    "check_xref": (
        s.XrefCheck,
        {
            "checks": [
                {
                    "ref_id": "x1",
                    "matches": False,
                    "mismatch_reason": "10.1(k)는 보증 불이행 사유이고 벌칙은 10.1(l)에 있다.",
                    "suggested_target": "cláusula 10.1(l)",
                }
            ]
        },
    ),
    "translate_clauses": (
        s.ClauseTranslations,
        {"translations": [{"clause_id": "c1", "text_ko": "가용률(Availability)은 93.4%이다."}]},
    ),
    "propose_mapping": (
        s.MappingProposals,
        {
            "proposals": [
                {"metric_key": "availability_pct", "row_index": 3, "reason": "행 라벨 일치"}
            ]
        },
    ),
}


@pytest.mark.parametrize("task", sorted(GOOD))
async def test_schema_round_trip_with_fake_reply(
    task: str, make_ctx: MakeCtx, fake: Any, log: Any
) -> None:
    schema, data = GOOD[task]
    fake.queue(task, FakeReply(output=data))
    out = await call(task, build_probe_payload(), ctx=make_ctx())
    assert isinstance(out, schema)
    assert out.model_dump(mode="json") == schema.model_validate(data).model_dump(mode="json")
    assert [r.outcome for r in log.records] == ["ok"]


def build_probe_payload() -> Any:
    return build_xref_payload([])


@pytest.mark.parametrize("task", sorted(GOOD))
async def test_extra_field_is_rejected(task: str, make_ctx: MakeCtx, fake: Any, log: Any) -> None:
    _, data = GOOD[task]
    fake.queue(task, FakeReply(output={**data, "total_mwh": 123}))
    with pytest.raises(LlmFailed):
        await call(task, build_probe_payload(), ctx=make_ctx())
    assert [r.outcome for r in log.records] == ["invalid_output"]


async def test_label_outside_the_type_list_is_rejected(
    make_ctx: MakeCtx, fake: Any, log: Any
) -> None:
    bad = {"labels": [{"clause_id": "c1", "label": "force_majeure", "confidence": "high"}]}
    fake.queue("classify_clauses", FakeReply(output=bad))
    with pytest.raises(LlmFailed) as info:
        await call("classify_clauses", build_probe_payload(), ctx=make_ctx())
    assert info.value.outcome == "invalid_output"
    assert [r.outcome for r in log.records] == ["invalid_output"]


def test_confidence_is_categorical_not_a_number() -> None:
    with pytest.raises(ValidationError):
        s.ClauseLabel(clause_id="c1", label="cure_period", confidence=0.93)  # type: ignore[arg-type]


def test_label_enum_matches_clause_types_yaml() -> None:
    allowed = set(s.ClauseTypeKey.__args__)  # type: ignore[attr-defined]
    assert allowed == set(load_clause_types().keys)


def test_schemas_have_no_free_numeric_fields() -> None:
    # Translation and mapping answers carry no numbers or cell values (rule 1, Q-04, D-22).
    assert set(s.ClauseTranslation.model_fields) == {"clause_id", "text_ko"}
    assert set(s.MappingProposal.model_fields) == {"metric_key", "row_index", "reason"}


def test_fake_outputs_validate_against_schemas() -> None:
    from covlens.llm.fake import FAKE_OUTPUTS

    for schema in (s.ClauseLabels, s.XrefCheck, s.ClauseTranslations, s.MappingProposals):
        assert schema.model_validate(FAKE_OUTPUTS[schema].model_dump()) == FAKE_OUTPUTS[schema]


def test_answer_id_helpers_flag_made_up_ids() -> None:
    labels = s.ClauseLabels.model_validate(
        {"labels": [{"clause_id": "zz", "label": "cure_period", "confidence": "low"}]}
    )
    assert unknown_clause_ids(labels, ["c1"]) == ["zz"]
    xref = s.XrefCheck(checks=[s.XrefCheckItem(ref_id="r9", matches=True)])
    assert unknown_ref_ids(xref, ["r1"]) == ["r9"]
    proposals = s.MappingProposals(
        proposals=[
            s.MappingProposal(metric_key="availability_pct", row_index=7),
            s.MappingProposal(metric_key="made_up", row_index=0),
            s.MappingProposal(metric_key="availability_pct", row_index=None),
        ]
    )
    assert invalid_mapping_choices(proposals, ["availability_pct"], row_count=3) == [
        "row:7",
        "metric:made_up",
    ]


# --- prompts ---------------------------------------------------------------------------------


@pytest.mark.parametrize("task", sorted(GOOD))
def test_prep_prompts_are_real_not_placeholders(task: str) -> None:
    text = load_prompt(f"{task}.md").text
    assert "Placeholder" not in text
    assert len(text) > 300


def test_translation_prompt_is_domain_translation() -> None:
    text = load_prompt("translate_clauses.md").text
    for needle in ("용어집", "정의어", "원어를 괄호로 병기", "직역하지 않는다", "하여야 한다"):
        assert needle in text


def test_mapping_prompt_forbids_values() -> None:
    assert "칸의 값" in load_prompt("propose_mapping.md").text


# --- payload builders (Q-04) -----------------------------------------------------------------


def _clauses(
    n: int, body: str = "The Licensee shall report within 10 Business Days."
) -> list[ClauseText]:
    return [ClauseText(clause_id=f"c{i}", text=f"{body} #{i}") for i in range(n)]


def test_classify_payload_splits_into_batches_of_20() -> None:
    payloads = build_classify_payloads(_clauses(45), {"cure_period": "치유 기간"})
    sizes = [len(json.loads(p.input)["clauses"]) for p in payloads]
    assert sizes == [BATCH_SIZE, BATCH_SIZE, 5]
    ids = [c["clause_id"] for p in payloads for c in json.loads(p.input)["clauses"]]
    assert ids == [f"c{i}" for i in range(45)]
    assert "cure_period" in payloads[0].fixed_context


def test_long_clause_is_clipped_so_a_whole_document_cannot_be_sent() -> None:
    tail = "END_OF_DOCUMENT_SENTINEL"
    clause = ClauseText(clause_id="c1", text=("word " * 3000) + tail)
    for payload in (
        build_classify_payloads([clause], {})[0],
        build_translate_payloads([clause], lang="en", project_code="vl")[0],
    ):
        sent = json.loads(payload.input)["clauses"][0]["text"]
        assert len(sent) <= MAX_CLAUSE_CHARS
        assert tail not in payload.input
        assert sent.endswith("[...]")


def test_xref_payload_is_clipped_and_capped() -> None:
    ref = XrefInput(
        ref_id="x1",
        ref_label="cláusula 10.1(k)",
        citing_text="a " * 2000 + "TAIL",
        target_clause_id="c9",
        target_text="b " * 2000 + "TAIL",
    )
    payload = build_xref_payload([ref])
    assert "TAIL" not in payload.input
    assert len(payload.input) < 2000
    with pytest.raises(ValueError):
        build_xref_payload([ref] * (BATCH_SIZE + 1))


def test_mapping_payload_has_row_labels_only() -> None:
    metrics = [MetricInfo("availability_pct", "가용률", "ratio", ("Availability %",))]
    payload = build_mapping_payload(metrics, ["Availability", "Revenue"])
    rows = json.loads(payload.input)["rows"]
    assert rows == [{"index": 0, "label": "Availability"}, {"index": 1, "label": "Revenue"}]
    assert set(rows[0]) == {"index", "label"}
    assert "availability_pct" in payload.fixed_context
    with pytest.raises(ValueError):
        build_mapping_payload(metrics, ["x"] * 301)


def test_translate_payload_picks_glossary_by_language_and_project() -> None:
    en = build_translate_payloads(_clauses(1), lang="en", project_code="vl")[0].fixed_context
    es = build_translate_payloads(_clauses(1), lang="es", project_code="at")[0].fixed_context
    assert "Availability" in en and "Exceptional Event" in en
    assert "Disponibilidad" not in en and "Terminación" not in en
    assert "Garantía de Cumplimiento" in es and "Terminación" in es
    assert "Availability" not in es and "Exceptional Event" not in es


def test_translate_payload_includes_only_defined_terms_the_batch_uses() -> None:
    clauses = [ClauseText(clause_id="c1", text="The Availability Target applies.")]
    defined = {"Availability Target": "the target in SC4", "Unused Term": "never appears"}
    payload = build_translate_payloads(
        clauses, lang="en", project_code="vl", defined_terms=defined
    )[0]
    assert json.loads(payload.input)["defined_terms"] == {
        "Availability Target": "the target in SC4"
    }


def test_translate_payload_batches_by_20() -> None:
    payloads = build_translate_payloads(_clauses(41), lang="en", project_code="vl")
    assert [len(json.loads(p.input)["clauses"]) for p in payloads] == [20, 20, 1]


def test_glossary_file_loads_with_both_projects() -> None:
    glossary = load_glossary()
    assert {"vl", "at"} <= set(glossary.projects)
    pairs = {(e.term, e.ko) for e in glossary.common}
    assert ("Availability", "가용률") in pairs
    assert ("Long-stop Date", "최종 기한") in pairs


# --- translation check (code, D-22) ----------------------------------------------------------

VL_SOURCE = (
    "The Availability of the Interconnector shall not fall below 93.4 per cent in the "
    "Relevant Year. Under Clause 10.1(k) the Licensee shall pay GBP 1,250,000 no later than "
    "30 June 2019, and the cure period is 30 days."
)
VL_GOOD = (
    "송전선의 가용률(Availability)은 해당 연도에 93.4%보다 낮아져서는 아니 된다. 10.1(k)에 따라 "
    "인가 사업자(Licensee)는 2019년 6월 30일까지 GBP 1,250,000(파운드)을 지급하여야 하며, "
    "치유 기간은 30일이다."
)


def _glossary() -> list[GlossaryEntry]:
    return load_glossary().entries_for("vl", "en")


def _kinds(translated: str, source: str = VL_SOURCE) -> list[str]:
    return [i.kind for i in check_translation(source, translated, _glossary())]


def test_correct_translation_passes() -> None:
    assert check_translation(VL_SOURCE, VL_GOOD, _glossary()) == []


def test_missing_plain_number_is_caught() -> None:
    assert _kinds(VL_GOOD.replace("치유 기간은 30일이다", "치유 기간이 있다")) == ["number_missing"]


def test_wrong_number_is_caught() -> None:
    assert "number_missing" in _kinds(VL_GOOD.replace("30일이다", "20일이다"))


def test_missing_percent_is_caught() -> None:
    assert _kinds(VL_GOOD.replace("93.4%", "93.4")) == ["percent_missing"]
    assert _kinds(VL_GOOD.replace("93.4%", "90%")) == ["percent_missing"]


def test_missing_or_wrong_date_is_caught() -> None:
    assert _kinds(VL_GOOD.replace("2019년 6월 30일", "2019년 7월 30일")) == ["date_missing"]
    assert _kinds(VL_GOOD.replace("2019년 6월 30일", "기한")) == ["date_missing"]


def test_iso_and_slash_dates_are_the_same_date() -> None:
    assert check_translation("Due by 30/06/2019.", "2019-06-30까지 이행한다.") == []
    assert check_translation("Due by June 30, 2019.", "2019. 6. 30.까지 이행한다.") == []
    assert check_translation("Vence el 30 de junio de 2019.", "2019년 6월 30일에 만료된다.") == []


def test_currency_amount_and_marker_are_checked() -> None:
    assert _kinds(VL_GOOD.replace("GBP 1,250,000(파운드)", "1,250,000")) == ["currency_missing"]
    assert _kinds(VL_GOOD.replace("1,250,000", "1,205,000")) == ["currency_missing"]


def test_currency_symbol_forms() -> None:
    assert check_translation("a fee of £500.", "£500의 수수료를 낸다.") == []
    assert [i.kind for i in check_translation("a fee of £500.", "수수료를 낸다.")] == [
        "currency_missing"
    ]


def test_missing_clause_number_is_caught() -> None:
    assert _kinds(VL_GOOD.replace("10.1(k)에 따라", "관련 조항에 따라")) == ["clause_ref_missing"]
    assert _kinds(VL_GOOD.replace("10.1(k)", "10.1(l)")) == ["clause_ref_missing"]


def test_spanish_clause_refs_with_and_without_space() -> None:
    src = "Conforme a la cláusula10.1(k) y al Anexo III, sujeto a la cláusula 7.1(d)."
    ok = "제10.1(k)조 및 Anexo III에 따라 제7.1(d)조의 적용을 받는다."
    assert check_translation(src, ok) == []
    kinds = [
        i.kind
        for i in check_translation(src, "제10.1(k)조 및 부속서에 따라 제7.1(d)조의 적용을 받는다.")
    ]
    assert kinds == ["clause_ref_missing"]


def test_spanish_number_format_matches_korean_format() -> None:
    assert check_translation("Un monto de 1.400 MW.", "1,400 MW 규모") == []
    assert check_translation("A margin of 0.95 applies.", "0.95의 여유가 적용된다.") == []
    assert [i.kind for i in check_translation("A margin of 0.95 applies.", "95의 여유")] == [
        "number_missing"
    ]


def test_glossary_violation_is_caught() -> None:
    assert _kinds(VL_GOOD.replace("가용률", "이용률")) == ["glossary_violation"]


def test_glossary_term_check_ignores_terms_absent_from_the_source() -> None:
    assert (
        check_translation("The cure period is 30 days.", "치유 기간은 30일이다.", _glossary()) == []
    )


def test_draft_term_rendered_differently_still_passes() -> None:
    # Licensee is a draft entry: the model may pick another practice term.
    assert _kinds(VL_GOOD.replace("인가 사업자", "면허 보유자")) == []
    es = load_glossary().entries_for("at", "es")
    assert check_translation("La Disponibilidad es 90%.", "이용률은 90%이다.", es) == []


def test_confirmed_term_rendered_differently_fails_in_either_language_scope() -> None:
    source = "The Long-stop Date is 30 June 2019."
    en = load_glossary().entries_for("vl", "en")
    assert check_translation(source, "최종 기한은 2019년 6월 30일이다.", en) == []
    kinds = [i.kind for i in check_translation(source, "마감일은 2019년 6월 30일이다.", en)]
    assert kinds == ["glossary_violation"]
    es = load_glossary().entries_for("at", "es")  # English entries are out of scope for es
    assert check_translation(source, "마감일은 2019년 6월 30일이다.", es) == []


def test_translate_payload_splits_fixed_and_recommended_terms() -> None:
    fixed_part, recommended_part = build_translate_payloads(
        _clauses(1), lang="en", project_code="vl"
    )[0].fixed_context.split("recommended_terms", 1)
    assert "Long-stop Date" in fixed_part and "COD" in fixed_part
    assert "Licensee" not in fixed_part and "Force Majeure" not in fixed_part
    assert "Licensee" in recommended_part and "Force Majeure" in recommended_part
    assert "Availability" not in recommended_part


def test_glossary_confirmed_entries_have_docs_sources() -> None:
    glossary = load_glossary()
    entries = [*glossary.common, *(e for es in glossary.projects.values() for e in es)]
    for e in entries:
        if e.status == "confirmed":
            assert e.source.startswith("docs/"), e.term
        else:
            assert "미확인" in e.source, e.term


def test_empty_translation_fails() -> None:
    assert _kinds("  ") == ["empty_translation"]


def test_issue_lists_the_lost_fragment_not_the_whole_clause() -> None:
    issues = check_translation(VL_SOURCE, VL_GOOD.replace("30일이다", "있다"))
    assert all(len(i.source_text) < 30 for i in issues)


def _cod_glossary() -> list[GlossaryEntry]:
    entry = GlossaryEntry(
        term="COD", ko="상업운전개시일", lang="en", source="docs/mock", status="confirmed"
    )
    return [entry]


def test_acronym_term_does_not_match_ordinary_word_codes() -> None:
    assert (
        check_translation("The Grid Codes apply.", "계통 규정이 적용된다.", _cod_glossary()) == []
    )
    assert check_translation("The cod is fresh.", "대구는 신선하다.", _cod_glossary()) == []


def test_acronym_term_still_enforced_when_uppercase() -> None:
    wrong = check_translation("The COD is near.", "개시일이 가깝다.", _cod_glossary())
    assert [i.kind for i in wrong] == ["glossary_violation"]
    plural = check_translation("The CODs are near.", "개시일이 가깝다.", _cod_glossary())
    assert [i.kind for i in plural] == ["glossary_violation"]
    assert check_translation("The COD is near.", "상업운전개시일이 가깝다.", _cod_glossary()) == []
