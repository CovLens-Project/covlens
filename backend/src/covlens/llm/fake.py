"""Fake LLM backend: fixed replies per task, scriptable failures. No network, no API key."""

from collections import defaultdict, deque
from dataclasses import dataclass, field

from pydantic import BaseModel

from covlens.llm import schemas
from covlens.llm.backend import LlmRequest, LlmResponse, Usage

# One fixed reply per output schema. E-02 filled the prep tasks; E-03 and E-04 do the rest.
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
    schemas.RuleDraft: schemas.RuleDraft(quote="mock quote", evidence_ids=["c1"]),
    schemas.InterpretationSet: schemas.InterpretationSet(),
    schemas.HypothesisSet: schemas.HypothesisSet(),
    schemas.QuestionSet: schemas.QuestionSet(),
    schemas.DraftParagraphs: schemas.DraftParagraphs(paragraphs=["모의 문단"]),
}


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
        return LlmResponse(
            output=output,
            model=reply.model or request.spec.model,
            stop_reason=reply.stop_reason,
            usage=reply.usage,
        )
