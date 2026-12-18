"""Extraction chain of one slot: Haiku, one retry with feedback, escalation (03 §4.5).

The chain only produces a `SlotDraft`; saving and review requests are the caller's. Models are
reached through `covlens.llm.call`; the escalation task comes from the task table
(`escalates_to`), never from a model name here.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.domain.config import ProjectConfig
from covlens.domain.rule_checks import RuleError, conflict, validate_rule
from covlens.graph.cross_references import CrossReferenceFinding, load_cross_reference_findings
from covlens.graph.rule_bundle import Bundle, SlotSpec
from covlens.graph.xref_check import XrefChecker
from covlens.llm import LlmContext, LlmError, call
from covlens.llm.prep import MetricInfo
from covlens.llm.rules import (
    RuleValidationError,
    SlotInfo,
    build_compare_interpretations_payload,
    build_extract_rule_payload,
    validate_rule_draft,
)
from covlens.llm.schemas import Interpretation, InterpretationSet, RuleDraft
from covlens.llm.tasks import get_task

EXTRACT = "extract_rule"
INTERPRET = "compare_interpretations"
_METRIC_CODES = {"unknown_metric", "unknown_input_ref"}
_FEEDBACK_CODE = {
    "evidence_unknown": "unknown_evidence_id",
    "quote_not_in_evidence": "quote_not_in_evidence",
    "threshold_not_in_quote": "threshold_not_in_quote",
    "upper_missing": "threshold_not_in_quote",
    "formula_missing": "unknown_formula",
    "formula_unknown": "unknown_formula",
    "ambiguity_note_missing": "missing_ambiguity_note",
}


@dataclass
class SlotDraft:
    """What the chain ended with. `draft` is None only when no model step gave an answer."""

    draft: RuleDraft | None
    task: str  # the task that produced `draft`
    errors: list[RuleValidationError]
    interpretations: list[Interpretation] | None = None
    mismatched_refs: bool = False
    conflicting: bool = False
    failure: str | None = None  # error type name when a call failed with no draft
    xref_findings: list[CrossReferenceFinding] = field(default_factory=list)
    xref_by_model: bool = False  # the findings come from `check_xref`, not the ingest check
    xref_unchecked: bool = False  # a `check_xref` call failed: the references stay unconfirmed

    @property
    def clean(self) -> bool:
        d = self.draft
        return d is not None and not self.errors and not d.ambiguous and not self.mismatched_refs


def _feedback(errors: Sequence[RuleError]) -> list[RuleValidationError]:
    return [
        RuleValidationError(
            code=_FEEDBACK_CODE[e.code],
            field=e.code,
            detail=e.message[:120],
        )
        for e in errors
    ]


def slot_metrics(config: ProjectConfig) -> list[MetricInfo]:
    """Metrics a slot expects that the metric list does not name (at.yaml: termination_right_date,
    cod_change_limit). A rule may use them, but they are not model cells, so they stay out of
    `config.metrics`, which drives the mapping of model rows (03 §4.3)."""
    named = {m.key for m in config.metrics}
    found: dict[str, MetricInfo] = {}
    for slot in config.slots:
        key = slot.expected_metric
        if key and key not in named and key not in found:
            found[key] = MetricInfo(key, key, "")
    return list(found.values())


def check_draft(
    draft: RuleDraft, texts: dict[str, str], config: ProjectConfig
) -> list[RuleValidationError]:
    """Code validation (`domain.rule_checks`) plus the metric keys of the project config."""
    errors = _feedback(validate_rule(draft, texts))
    metric_keys = [m.key for m in config.metrics] + [m.key for m in slot_metrics(config)]
    metric_errors = validate_rule_draft(draft, texts, set(config.formulas.values()), metric_keys)
    return errors + [e for e in metric_errors if e.code in _METRIC_CODES]


def with_slot_formula[T: (RuleDraft, Interpretation)](out: T, slot: SlotSpec) -> T:
    """A configured slot names its formula (config `expected_formula`); the model may leave it out.

    The formula is part of the slot, not of the reading, so a draft or a reading the model gave
    without one takes the slot's. Otherwise a person's choice of reading stored a rule no calc
    could run, and the COD item came out "undeterminable" on a fresh database (I-54). A formula
    the model did name is kept: the rule checks still test it against the registry.
    """
    if slot.expected_formula is None or out.formula_id is not None:
        return out
    return out.model_copy(update={"formula_id": slot.expected_formula})


@dataclass
class Extractor:
    session: AsyncSession
    ctx: LlmContext
    config: ProjectConfig
    xref: XrefChecker | None = None

    def _slot_info(self, slot: SlotSpec) -> SlotInfo:
        return SlotInfo(
            slot_key=slot.slot_key,
            clause_type=slot.clause_type,
            expected_metric=slot.expected_metric,
            expected_formula=slot.expected_formula,
            query=slot.query,
        )

    @property
    def _metrics(self) -> list[MetricInfo]:
        named = [MetricInfo(m.key, m.name_ko, m.unit) for m in self.config.metrics]
        return named + slot_metrics(self.config)

    @property
    def _formulas(self) -> Collection[str]:
        return set(self.config.formulas.values())

    async def _extract(
        self,
        task: str,
        slot: SlotSpec,
        bundle: Bundle,
        errors: Sequence[RuleValidationError] = (),
    ) -> RuleDraft | LlmError:
        payload = build_extract_rule_payload(
            self._slot_info(slot),
            bundle.items(),
            bundle.defined_terms,
            bundle.prior_feedback,
            errors,
            metrics=self._metrics,
            formula_ids=self._formulas,
        )
        try:
            out = await call(task, payload, ctx=self.ctx)
        except LlmError as exc:
            return exc
        if not isinstance(out, RuleDraft):
            raise TypeError(f"{task} returned {type(out).__name__}")
        return with_slot_formula(out, slot)

    async def run(
        self, slot: SlotSpec, bundle: Bundle, *, reference_only: bool = False
    ) -> SlotDraft:
        """`reference_only`: no verdict uses the rule (D-54), so one Haiku read with its single
        validation retry is all it gets: no escalation, no readings, no reference check."""
        texts = bundle.texts
        conflicting = conflict(bundle.conflict_items())
        draft: RuleDraft | None = None
        errors: list[RuleValidationError] = []
        task = EXTRACT
        last_failure: LlmError | None = None

        first = await self._extract(EXTRACT, slot, bundle)
        if isinstance(first, RuleDraft):
            draft, errors = first, check_draft(first, texts, self.config)
            if errors:
                retry = await self._extract(EXTRACT, slot, bundle, errors)
                if isinstance(retry, RuleDraft):
                    draft, errors = retry, check_draft(retry, texts, self.config)
                else:
                    last_failure = retry
        else:
            last_failure = first

        if not reference_only and (draft is None or errors or draft.ambiguous or conflicting):
            escalated_task = get_task(EXTRACT).escalates_to
            if escalated_task is None:
                raise LookupError(f"{EXTRACT} has no escalation task")
            second = await self._extract(escalated_task, slot, bundle, errors)
            if isinstance(second, RuleDraft):
                draft, task = second, escalated_task
                errors = check_draft(second, texts, self.config)
                last_failure = None
            else:
                last_failure = second

        if draft is None:
            failure = type(last_failure).__name__ if last_failure else "unknown"
            return SlotDraft(None, task, errors, conflicting=conflicting, failure=failure)

        known_ids = [e for e in draft.evidence_ids if e in texts]
        code_findings = await load_cross_reference_findings(self.session, known_ids)
        model_findings: list[CrossReferenceFinding] = []
        unchecked = False
        # D-43 (3): the model reads the references only of a draft that passed the code checks,
        # and not when the code check already sent it to a person.
        if (
            self.xref is not None
            and not reference_only
            and not code_findings
            and not errors
            and not draft.ambiguous
        ):
            checked = await self.xref.check(self.session, self.ctx, known_ids)
            model_findings, unchecked = checked.mismatches, checked.failed
        result = SlotDraft(
            draft,
            task,
            errors,
            mismatched_refs=bool(code_findings),
            conflicting=conflicting,
            xref_findings=code_findings or model_findings,
            xref_unchecked=unchecked,
            xref_by_model=bool(model_findings),
        )
        if not result.clean and not reference_only:
            result.interpretations = await self._interpretations(slot, bundle)
        return result

    async def _interpretations(self, slot: SlotSpec, bundle: Bundle) -> list[Interpretation] | None:
        payload = build_compare_interpretations_payload(
            self._slot_info(slot),
            bundle.items(),
            bundle.defined_terms,
            bundle.prior_feedback,
            metrics=self._metrics,
            formula_ids=self._formulas,
        )
        try:
            out: BaseModel = await call(INTERPRET, payload, ctx=self.ctx)
        except LlmError:
            return None
        if not isinstance(out, InterpretationSet):
            raise TypeError(f"{INTERPRET} returned {type(out).__name__}")
        return [with_slot_formula(reading, slot) for reading in out.interpretations]
