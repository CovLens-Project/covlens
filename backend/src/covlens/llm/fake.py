"""Fake LLM backend: fixed replies per task, scriptable failures. No network, no API key."""

import datetime as dt
import json
from collections import defaultdict, deque
from dataclasses import dataclass, field

from pydantic import BaseModel

from covlens.llm import schemas
from covlens.llm.backend import LlmRequest, LlmResponse, Usage

# One fixed reply per output schema. E-02 filled the prep tasks, E-03 the rule tasks,
# E-04 the explain tasks.
FAKE_OUTPUTS: dict[type[BaseModel], BaseModel] = {
    schemas.ClauseLabels: schemas.ClauseLabels(
        labels=[schemas.ClauseLabel(clause_id="c1", label="not_applicable", confidence="high")]
    ),
    schemas.XrefCheck: schemas.XrefCheck(checks=[schemas.XrefCheckItem(ref_id="x1", matches=True)]),
    schemas.ClauseTranslations: schemas.ClauseTranslations(
        translations=[schemas.ClauseTranslation(clause_id="c1", text_ko="모의 번역")]
    ),
    schemas.MappingProposals: schemas.MappingProposals(
        proposals=[
            schemas.MappingProposal(metric_key="availability_pct", row_index=0, reason="모의 제안")
        ]
    ),
    schemas.RuleDraft: schemas.RuleDraft(
        slot_key="availability_target",
        metric="availability_pct",
        comparator=">=",
        threshold=schemas.Threshold(value="93.4", unit="%"),
        period="annual",
        deductions=[schemas.Deduction(label="permitted_outage", description="모의 허용 정전")],
        consequence="모의 결과 설명",
        formula_id="vl.availability",
        input_refs=["availability_pct"],
        quote="mock quote: availability of at least 93.4%",
        evidence_ids=["c1"],
    ),
    schemas.InterpretationSet: schemas.InterpretationSet(
        interpretations=[
            schemas.Interpretation(
                label="모의 해석 A",
                description="모의: 허용 정전을 제외하고 계산한다.",
                metric="availability_pct",
                comparator=">=",
                threshold=schemas.Threshold(value="93.4", unit="%"),
                formula_id="vl.availability",
                evidence_ids=["c1"],
            ),
            schemas.Interpretation(
                label="모의 해석 B",
                description="모의: 허용 정전을 포함해 계산한다.",
                metric="availability_pct",
                comparator=">=",
                threshold=schemas.Threshold(value="93.4", unit="%"),
                formula_id="vl.availability",
                evidence_ids=["c1"],
            ),
        ]
    ),
    schemas.HypothesisSet: schemas.HypothesisSet(
        hypotheses=[
            schemas.Hypothesis(
                statement="모의: 승인되지 않은 정전이 가용률을 낮췄을 수 있다.",
                check=schemas.QueryActualsCheck(
                    tool="query_actuals",
                    args=schemas.QueryActualsArgs(
                        metric="availability_pct",
                        period_from=dt.date(2025, 1, 1),
                        period_to=dt.date(2025, 12, 31),
                    ),
                ),
                evidence_ids=["c1"],
            )
        ]
    ),
    schemas.QuestionSet: schemas.QuestionSet(
        questions=[
            schemas.Question(
                to_role="om_contractor",
                text="모의: 승인 기록이 없는 정전의 사유와 승인 여부를 알려 주실 수 있습니까?",
                reason="모의: 승인되지 않은 정전 가설을 조회로 확인하지 못했다.",
            )
        ]
    ),
    schemas.DraftParagraphs: schemas.DraftParagraphs(
        paragraphs=[
            [
                schemas.DraftSentence(
                    sentence="모의 자료 기준으로 가용률은 기준값 93.4%와 비교해 주의 단계다.",
                    evidence_ids=["c1"],
                )
            ]
        ]
    ),
}

_DEFAULT_XREF = schemas.XrefCheck(checks=[schemas.XrefCheckItem(ref_id="x1", matches=True)])


@dataclass
class FakeReply:
    """One scripted reply. Leave a field at its default to get the normal behaviour."""

    output: object | None = None  # BaseModel, dict (schema mismatch tests) or str (JSON)
    stop_reason: str = "end_turn"
    model: str | None = None  # simulate a server-side fallback answering instead
    usage: Usage = field(default_factory=lambda: Usage(input_tokens=100, output_tokens=50))
    error: Exception | None = None  # simulate an API failure after SDK retries

    @classmethod
    def refusal(cls, **kw: object) -> "FakeReply":
        return cls(stop_reason="refusal", **kw)  # type: ignore[arg-type]

    @classmethod
    def max_tokens(cls, **kw: object) -> "FakeReply":
        return cls(stop_reason="max_tokens", **kw)  # type: ignore[arg-type]


class FakeBackend:
    def __init__(self) -> None:
        self.requests: list[LlmRequest] = []
        self._scripted: defaultdict[str, deque[FakeReply]] = defaultdict(deque)

    def queue(self, task: str, *replies: FakeReply) -> None:
        self._scripted[task].extend(replies)

    async def complete(self, request: LlmRequest) -> LlmResponse:
        self.requests.append(request)
        queue = self._scripted[request.spec.name]
        reply = queue.popleft() if queue else FakeReply()
        if reply.error is not None:
            raise reply.error
        output = reply.output
        if output is None and reply.stop_reason == "end_turn":
            output = FAKE_OUTPUTS[request.spec.schema]
            if request.spec.schema is schemas.XrefCheck:
                output = _all_match(request)
        return LlmResponse(
            output=output,
            model=reply.model or request.spec.model,
            stop_reason=reply.stop_reason,
            usage=reply.usage,
        )


def _all_match(request: LlmRequest) -> schemas.XrefCheck:
    """Every reference that was sent fits its target, so ids are always ones that were sent."""
    try:
        refs = json.loads(request.payload.input).get("references", [])
    except (ValueError, AttributeError):
        return _DEFAULT_XREF
    return schemas.XrefCheck(
        checks=[schemas.XrefCheckItem(ref_id=r["ref_id"], matches=True) for r in refs]
    )
