"""A fake LLM that answers from the request it was sent, so ids and quotes always check out.

The rule answers come from a small script per case (`RuleScript`): the quote and the threshold
are copied from the invented MOCK clause text, never invented here. The model gives no
verdict number: calc and judge do (rule 1).
"""

import json
from dataclasses import dataclass
from typing import Any

from covlens.llm import schemas
from covlens.llm.backend import LlmRequest, LlmResponse, Usage
from covlens.llm.fake import FAKE_OUTPUTS, FakeBackend

from .mockdocs import load_case


@dataclass(frozen=True)
class RuleScript:
    """What the model returns for one slot of the project config."""

    metric: str
    comparator: str
    value: str
    quote: str
    formula_id: str
    unit: str = ""
    period: str | None = None
    input_refs: tuple[str, ...] = ()
    # Further clauses the rule rests on (a substring each), cited besides the quote's clause.
    also_cites: tuple[str, ...] = ()


class ScriptedBackend(FakeBackend):
    def __init__(self, rules: dict[str, RuleScript], labels: dict[str, str]) -> None:
        super().__init__()
        self.rules = rules  # slot key -> the rule the model "reads" there
        self.labels = labels  # clause_no -> clause type

    def tasks(self) -> list[str]:
        return [r.spec.name for r in self.requests]

    def count(self, task: str) -> int:
        return self.tasks().count(task)

    async def complete(self, request: LlmRequest) -> LlmResponse:
        self.requests.append(request)
        name = request.spec.name
        body = json.loads(request.payload.input)
        output: Any = FAKE_OUTPUTS[request.spec.schema]
        if name == "classify_clauses":
            output = schemas.ClauseLabels(
                labels=[
                    schemas.ClauseLabel(
                        clause_id=c["clause_id"],
                        label=self.labels.get(c["clause_id"], "not_applicable"),  # type: ignore[arg-type]
                        confidence="high",
                    )
                    for c in body["clauses"]
                ]
            )
        elif name == "translate_clauses":
            # Echoing the source keeps every number and term, so the code checks pass.
            output = schemas.ClauseTranslations(
                translations=[
                    schemas.ClauseTranslation(clause_id=c["clause_id"], text_ko=c["text"])
                    for c in body["clauses"]
                ]
            )
        elif name == "propose_mapping":
            output = schemas.MappingProposals(proposals=[])
        elif name in ("extract_rule", "extract_rule_escalated"):
            output = self._rule_draft(request, body)
        elif name == "check_xref":
            output = _xref_answers(body)
        elif name == "draft_paragraphs":
            output = _draft(request)
        return LlmResponse(
            output=output,
            model=request.spec.model,
            stop_reason="end_turn",
            usage=Usage(input_tokens=10, output_tokens=5),
        )

    def _rule_draft(self, request: LlmRequest, body: dict[str, Any]) -> schemas.RuleDraft:
        slot = json.loads(request.payload.fixed_context.split("slot:\n", 1)[1].split("\n", 1)[0])
        script = self.rules[slot["slot_key"]]
        cited = [e["evidence_id"] for e in body["evidence"] if script.quote in e["text"]]
        if not cited:
            raise LookupError(f"no evidence holds the quote of slot {slot['slot_key']}")
        return schemas.RuleDraft(
            slot_key=slot["slot_key"],
            metric=script.metric,
            comparator=script.comparator,  # type: ignore[arg-type]
            threshold=schemas.Threshold(value=script.value, unit=script.unit),
            period=script.period,
            consequence="모의 결과 설명",
            formula_id=script.formula_id,
            input_refs=list(script.input_refs),
            quote=script.quote,
            evidence_ids=cited[:1]
            + [
                e["evidence_id"]
                for part in script.also_cites
                for e in body["evidence"]
                if part in e["text"] and e["evidence_id"] not in cited[:1]
            ],
        )


def _draft(request: LlmRequest) -> schemas.DraftParagraphs:
    """One sentence that names no number, so the draft checks pass for any finding."""
    fixed = request.payload.fixed_context
    refs = json.loads(fixed.split("evidence_refs (cite these ids only):\n", 1)[1])
    return schemas.DraftParagraphs(
        paragraphs=[
            [
                schemas.DraftSentence(
                    sentence="모의 자료 기준으로 이 항목의 판정은 판정표를 따른다.",
                    evidence_ids=[refs[0]["evidence_id"]],
                )
            ]
        ]
    )


def _xref_answers(body: dict[str, Any]) -> schemas.XrefCheck:
    """CASE-3 expected.cross_reference_finding: a sentence about the delay penalty cites
    "cláusula 10.1(k)", but 10.1(k) is about the guarantee and the penalty text is 10.1(l).
    Every other reference fits its target."""
    finding = load_case("case3_atsolar_cod.json")["expected"]["cross_reference_finding"]
    wrong = finding["written_reference"]  # "cláusula 10.1(k)"
    right = finding["where_penalty_text_is"].split()[-1]  # "10.1(l)"
    checks = []
    for ref in body["references"]:
        bad = wrong in ref["ref_label"] or ref["ref_label"] in wrong
        checks.append(
            schemas.XrefCheckItem(
                ref_id=ref["ref_id"],
                matches=not bad,
                mismatch_reason="모의: 인용 문장은 지연 벌칙인데 대상 조항은 보증을 다룬다."
                if bad
                else "",
                suggested_target=right if bad else None,
            )
        )
    return schemas.XrefCheck(checks=checks)
