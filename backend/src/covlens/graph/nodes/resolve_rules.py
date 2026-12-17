"""Node `resolve_rules` (03 §4.5): one rule per slot, then the coverage report.

Per slot, in this order: a rule a person revised in this run, an approved rule whose basis
clause texts are unchanged, then search and extraction. Nothing is approved here: a new rule
is `pending_approval`, or `needs_human` with its readings when it is ambiguous (D-32).
"""

import datetime as dt
import hashlib
import json
import uuid
from collections.abc import Callable, Collection
from dataclasses import asdict, dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models import (
    Clause,
    ClauseRef,
    CoverageReport,
    Project,
    ReviewRequest,
    RuleVersion,
)
from covlens.db.models.review import REQUEST_PENDING
from covlens.domain.config import ClauseTypes, ProjectConfig, load_clause_types, load_project
from covlens.domain.types import ReviewRequestKind, RuleStatus
from covlens.graph.cross_references import (
    CrossReferenceFinding,
    find_cross_reference_findings,
    load_cross_reference_findings,
)
from covlens.graph.deps import get_deps, get_sessions
from covlens.graph.model_rules import model_rule_specs, new_rule, same_rule
from covlens.graph.prep_inputs import TEXT_ROLES, run_input_versions
from covlens.graph.rule_bundle import (
    Bundle,
    SlotSpec,
    build_bundle,
    build_slot_set,
    is_reference_only,
    labelled_clauses,
    type_phrase,
)
from covlens.graph.rule_extraction import EXTRACT, INTERPRET, Extractor, SlotDraft
from covlens.graph.state import PrepResult, RunState
from covlens.graph.xref_check import XrefChecker
from covlens.ingest.clauses import clause_evidence_id
from covlens.llm.prompts import prompt_for
from covlens.llm.schemas import Interpretation, RuleDraft
from covlens.llm.tasks import get_task
from covlens.search.embedder import Embedder
from covlens.tools import missing_types, rules_memory
from covlens.tools.search import parse_evidence_id

__all__ = [
    "CrossReferenceFinding",
    "find_cross_reference_findings",
    "load_cross_reference_findings",
    "run",
]

NODE = "resolve_rules"
PREP_KEY = "rules"
HUMAN_AUTHOR_PREFIX = "user:"

# Slot results (also the values in the coverage report).
HUMAN = "human"
EXISTING = "existing"
MISSING = "missing"
FAILED = "failed"

# Reason codes; the screen turns them into Korean.
NO_EVIDENCE = "no_evidence"
PREP_CLAUSES_FAILED = "prep_clauses_failed"
LLM_FAILED = "llm_failed"
CROSS_REFERENCE_MISMATCH = "cross_reference_mismatch"
# The slot's rule is recorded, but no verdict reads it and nobody is asked about it (D-54).
REFERENCE_ONLY = "reference_only"
XREF_NOTE_CHARS = 200  # the request carries numbers and a short reason, not clause text


@dataclass
class SlotOutcome:
    slot: SlotSpec
    status: str  # a RuleStatus value, HUMAN, EXISTING, MISSING or FAILED
    rule_version_id: uuid.UUID | None = None
    reason: str | None = None

    @property
    def has_rule(self) -> bool:
        return self.rule_version_id is not None


@dataclass
class Tally:
    work: int = 0
    reuse: int = 0
    warnings: list[dict[str, Any]] = field(default_factory=list)

    def warn(self, code: str, message: str, **extra: Any) -> None:
        self.warnings.append({"source": NODE, "code": code, "message": message, **extra})


@dataclass
class Scope:
    """Everything one pass over the slots needs."""

    session: AsyncSession
    embedder_factory: Callable[[], Embedder]
    config: ProjectConfig
    clause_types: ClauseTypes
    project_id: uuid.UUID
    run_id: uuid.UUID
    input_set_id: uuid.UUID
    reference_date: dt.date
    version_ids: list[uuid.UUID]
    current_hashes: set[str]
    evidence_by_hash: dict[str, str]
    llm_ctx_factory: Any
    tally: Tally
    xref: XrefChecker = field(default_factory=XrefChecker)


def _rule_from_draft(
    scope: Scope, slot: SlotSpec, bundle: Bundle, draft: RuleDraft, result: SlotDraft
) -> RuleVersion:
    hashes = {c.evidence_id: c.text_hash for c in bundle.clauses}
    status = RuleStatus.PENDING_APPROVAL if result.clean else RuleStatus.NEEDS_HUMAN
    return RuleVersion(
        project_id=scope.project_id,
        slot_key=slot.slot_key,
        run_id=scope.run_id,
        input_set_id=scope.input_set_id,
        metric=draft.metric,
        comparator=draft.comparator,
        threshold=draft.threshold.model_dump(mode="json"),
        period=draft.period,
        deductions=[d.model_dump(mode="json") for d in draft.deductions],
        consequence=draft.consequence,
        # NOT NULL column: an ambiguous draft may have no formula; "" is never registered,
        # so compare treats the rule as unusable until a person fixes it.
        formula_id=draft.formula_id or "",
        input_refs=list(draft.input_refs),
        evidence_ids=list(draft.evidence_ids),
        basis_clause_hashes=[hashes[e] for e in draft.evidence_ids if e in hashes],
        quote=draft.quote,
        status=status.value,
        interpretations=(
            [i.model_dump(mode="json") for i in result.interpretations]
            if result.interpretations
            else None
        ),
        author=f"llm:{get_task(result.task).model}",
    )


def _options(interpretations: list[Interpretation] | None) -> list[dict[str, Any]] | None:
    if not interpretations:
        return None
    return [
        {"value": str(i), "label": item.label, "preview": {"description": item.description}}
        for i, item in enumerate(interpretations)
    ]


def _request_for(
    scope: Scope, slot: SlotSpec, rule: RuleVersion, draft: RuleDraft, result: SlotDraft
) -> ReviewRequest:
    if result.errors:
        why = "validation_failed: " + ", ".join(sorted({e.code for e in result.errors}))
    elif draft.ambiguous:
        why = draft.ambiguity_note
    elif result.mismatched_refs:
        why = CROSS_REFERENCE_MISMATCH
    else:
        why = "needs_human"
    asks_reading = bool(result.interpretations) or draft.ambiguous or result.mismatched_refs
    return ReviewRequest(
        run_id=scope.run_id,
        input_set_id=scope.input_set_id,
        kind=(ReviewRequestKind.INTERPRETATION if asks_reading else ReviewRequestKind.RULE).value,
        target_id=rule.id,
        why=why,
        options=_options(result.interpretations),
        impact={
            "slot_key": slot.slot_key,
            "clause_type": slot.clause_type,
            "evidence_ids": list(draft.evidence_ids),
            "conflict": result.conflicting,
            "cross_references": [
                {
                    "clause_no": f.from_clause_no,
                    "written": f.written_reference,
                    "suggested": f.suggested_reference,
                }
                for f in result.xref_findings
            ],
        },
        status=REQUEST_PENDING,
    )


def _cross_reference_request(
    scope: Scope, slot: SlotSpec, rule: RuleVersion, draft: RuleDraft, result: SlotDraft
) -> ReviewRequest:
    """`check_xref` found a reference that does not fit its target (D-43 (3)). The rule stays
    `pending_approval` and its own approval request carries the finding, so a person checks
    the reference before the rule reaches long-term memory. No verdict waits for it."""
    return ReviewRequest(
        run_id=scope.run_id,
        input_set_id=scope.input_set_id,
        kind=ReviewRequestKind.RULE.value,
        target_id=rule.id,
        why=CROSS_REFERENCE_MISMATCH,
        options=None,
        impact={
            "slot_key": slot.slot_key,
            "clause_type": slot.clause_type,
            "evidence_ids": list(draft.evidence_ids),
            "cross_references": [
                {
                    "clause_no": f.from_clause_no,
                    "written": f.written_reference,
                    "suggested": f.suggested_reference,
                    "expected": (f.check_note or "")[:XREF_NOTE_CHARS],
                }
                for f in result.xref_findings
            ],
        },
        status=REQUEST_PENDING,
    )


async def _latest_rules(scope: Scope) -> dict[str, RuleVersion]:
    """This run's rules per slot, newest last wins (a revise re-entry, or a retried node)."""
    rows = await scope.session.scalars(
        select(RuleVersion)
        .where(RuleVersion.run_id == scope.run_id, RuleVersion.input_set_id == scope.input_set_id)
        .order_by(RuleVersion.created_at)
    )
    return {r.slot_key: r for r in rows}


def _remap_evidence(scope: Scope, old: RuleVersion, old_hashes: dict[str, str]) -> list[str]:
    """Point a reused rule at this run's clauses that carry the same text (CASE-1 SC4)."""
    return [scope.evidence_by_hash.get(old_hashes.get(e, ""), e) for e in old.evidence_ids]


async def _reuse(
    scope: Scope,
    slot: SlotSpec,
    approved: RuleVersion,
    *,
    status: str = RuleStatus.REUSED.value,
    interpretations: Any = None,
    link_source: bool = True,
) -> RuleVersion:
    old_hashes: dict[str, str] = {}
    for evidence_id in approved.evidence_ids:
        version_id, clause_no = parse_evidence_id(evidence_id)
        row = (
            await scope.session.execute(
                select(Clause.text_hash).where(
                    Clause.document_version_id == version_id, Clause.clause_no == clause_no
                )
            )
        ).scalar_one_or_none()
        if row is not None:
            old_hashes[evidence_id] = row
    copy = RuleVersion(
        project_id=scope.project_id,
        slot_key=slot.slot_key,
        run_id=scope.run_id,
        input_set_id=scope.input_set_id,
        metric=approved.metric,
        comparator=approved.comparator,
        threshold=approved.threshold,
        period=approved.period,
        deductions=approved.deductions,
        consequence=approved.consequence,
        formula_id=approved.formula_id,
        input_refs=approved.input_refs,
        evidence_ids=_remap_evidence(scope, approved, old_hashes),
        basis_clause_hashes=list(approved.basis_clause_hashes),
        quote=approved.quote,
        status=status,
        interpretations=interpretations,
        author=approved.author,
        supersedes_id=approved.id if link_source else None,
    )
    scope.session.add(copy)
    await scope.session.flush()
    return copy


_CHAIN = (EXTRACT, "extract_rule_escalated", INTERPRET, "check_xref")


def _digest(parts: Any) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()


async def _xref_context(scope: Scope, bundle: Bundle) -> list[Any]:
    """The cross-reference check reads clauses outside the bundle (the cited targets) and the
    ingest flags on each reference; both must be unchanged for an answer to stand."""
    out: list[Any] = []
    for item in bundle.clauses:
        clause = (
            await scope.session.execute(
                select(Clause).where(
                    Clause.document_version_id == item.document_version_id,
                    Clause.clause_no == item.clause_no,
                )
            )
        ).scalar_one_or_none()
        if clause is None:
            continue
        rows = await scope.session.execute(
            select(ClauseRef, Clause.text_hash)
            .outerjoin(Clause, Clause.id == ClauseRef.to_clause_id)
            .where(ClauseRef.from_clause_id == clause.id)
            .order_by(ClauseRef.to_clause_no, ClauseRef.kind)
        )
        out.append(
            [
                item.text_hash,
                [
                    [r.to_clause_no, r.kind, r.broken, r.mismatch, r.suggested_target, target]
                    for r, target in rows.all()
                ],
            ]
        )
    return sorted(out, key=str)


async def _extraction_key(scope: Scope, slot: SlotSpec, bundle: Bundle) -> str:
    """One hash over everything that can change what the extraction chain returns: the slot,
    the project settings the payload and the validation read, the evidence and its glossary, the
    prompts, the models with their escalation, and the clauses the reference check reads."""
    cfg = scope.config
    tasks = [get_task(n) for n in _CHAIN]
    return _digest(
        {
            "slot": asdict(slot),
            "metrics": [m.model_dump(mode="json") for m in cfg.metrics],
            "formulas": cfg.formulas,
            "slots": [s.model_dump(mode="json") for s in cfg.slots],
            # Number and document too: the prompt labels clauses by number, and the conflict
            # check compares documents.
            "bundle": sorted(
                {(str(c.document_version_id), c.clause_no, c.text_hash) for c in bundle.clauses}
            ),
            "defined_terms": bundle.defined_terms,
            "prompts": {t.name: prompt_for(t).version for t in tasks},
            "tasks": [[t.name, t.model, t.effort, t.max_tokens, t.escalates_to] for t in tasks],
            "xref": await _xref_context(scope, bundle),
        }
    )


async def _copy_unchanged_extraction(
    scope: Scope, slot: SlotSpec, bundle: Bundle
) -> SlotOutcome | None:
    """An earlier run read the same clause bodies with the same prompts and its rule still waits
    for a person: copy it, with its status and its review request, instead of asking the models
    again. The source is named only in the audit event: `supersedes_id` stays empty so a version
    number does not climb with every run."""
    key = await _extraction_key(scope, slot, bundle)
    source = await rules_memory.find_unchanged_extraction(
        scope.session, scope.project_id, slot.slot_key, extraction_key=key
    )
    if source is None:
        return None
    copy = await _reuse(
        scope,
        slot,
        source,
        status=source.status,
        interpretations=source.interpretations,
        link_source=False,
    )
    rules_memory.record_extraction(scope.session, copy, extraction_key=key, copied_from=source.id)
    moved = dict(zip(source.evidence_ids, copy.evidence_ids, strict=True))
    # A reference-only slot asks nobody, even if the source was made before it was one.
    for request in (
        []
        if is_reference_only(slot, scope.config)
        else await scope.session.scalars(
            select(ReviewRequest).where(
                ReviewRequest.target_id == source.id,
                ReviewRequest.kind.in_(
                    (ReviewRequestKind.RULE.value, ReviewRequestKind.INTERPRETATION.value)
                ),
                ReviewRequest.status == REQUEST_PENDING,
            )
        )
    ):
        impact = dict(request.impact or {})
        if "evidence_ids" in impact:
            impact["evidence_ids"] = [moved.get(e, e) for e in impact["evidence_ids"]]
        scope.session.add(
            ReviewRequest(
                run_id=scope.run_id,
                input_set_id=scope.input_set_id,
                kind=request.kind,
                target_id=copy.id,
                why=request.why,
                options=request.options,
                impact=impact,
                status=REQUEST_PENDING,
            )
        )
    scope.tally.reuse += 1
    return SlotOutcome(slot, copy.status, copy.id)


async def _extract_and_save(scope: Scope, slot: SlotSpec, bundle: Bundle) -> SlotOutcome:
    copied = await _copy_unchanged_extraction(scope, slot, bundle)
    if copied is not None:
        return copied
    ctx = scope.llm_ctx_factory()
    ctx.evidence_ids = bundle.evidence_ids
    reference_only = is_reference_only(slot, scope.config)
    result = await Extractor(scope.session, ctx, scope.config, scope.xref).run(
        slot, bundle, reference_only=reference_only
    )
    scope.tally.work += 1
    if result.xref_unchecked:
        scope.tally.warn(
            "xref_check_failed",
            "cross references of the basis clauses were not checked",
            slot_key=slot.slot_key,
        )
    if result.draft is None:
        scope.tally.warn(
            LLM_FAILED,
            "no model answered for the slot",
            slot_key=slot.slot_key,
            error=result.failure,
        )
        if not reference_only:
            scope.session.add(
                ReviewRequest(
                    run_id=scope.run_id,
                    input_set_id=scope.input_set_id,
                    kind=ReviewRequestKind.RULE.value,
                    target_id=None,
                    why=LLM_FAILED,
                    options=None,
                    impact={"slot_key": slot.slot_key, "clause_type": slot.clause_type},
                    status=REQUEST_PENDING,
                )
            )
        return SlotOutcome(slot, FAILED, reason=LLM_FAILED)
    rule = _rule_from_draft(scope, slot, bundle, result.draft, result)
    scope.session.add(rule)
    await scope.session.flush()
    rules_memory.record_extraction(
        scope.session, rule, extraction_key=await _extraction_key(scope, slot, bundle)
    )
    if reference_only:
        pass  # recorded for the coverage report; no request, no readings (D-54)
    elif not result.clean:
        scope.session.add(_request_for(scope, slot, rule, result.draft, result))
        if result.interpretations is None:
            scope.tally.warn(
                "interpretations_unavailable",
                "readings could not be listed",
                slot_key=slot.slot_key,
            )
    elif result.xref_by_model:
        scope.session.add(_cross_reference_request(scope, slot, rule, result.draft, result))
    return SlotOutcome(slot, rule.status, rule.id)


async def _resolve_slot(
    scope: Scope,
    slot: SlotSpec,
    *,
    human: RuleVersion | None,
    existing: RuleVersion | None,
    clauses_failed: bool,
    labelled: list[Clause],
) -> SlotOutcome:
    if human is not None:
        return SlotOutcome(slot, HUMAN, human.id)
    if clauses_failed:
        return SlotOutcome(slot, MISSING, reason=PREP_CLAUSES_FAILED)
    if existing is not None:
        scope.tally.reuse += 1
        return SlotOutcome(slot, EXISTING, existing.id)
    approved = await rules_memory.get(
        scope.session, scope.project_id, slot.slot_key, scope.current_hashes
    )
    if approved is not None:
        copy = await _reuse(scope, slot, approved)
        scope.tally.reuse += 1
        return SlotOutcome(slot, RuleStatus.REUSED.value, copy.id)

    async def find(mode: Any = "hybrid", query: str | None = None) -> Bundle:
        if not scope.version_ids:  # nothing to search; also keeps the embedder untouched
            return Bundle()
        return await build_bundle(
            scope.session,
            scope.embedder_factory(),
            slot,
            project_id=scope.project_id,
            version_ids=scope.version_ids,
            reference_date=scope.reference_date,
            # A synthetic slot has no query of its own that is better than its labels.
            labelled=labelled if slot.synthetic else (),
            mode=mode,
            query=query,
        )

    # A synthetic slot has no query worth a semantic search: its clauses were labelled, and
    # without labels only an exact keyword match counts (hybrid search never comes back empty).
    bundle = await find() if not slot.synthetic or labelled else Bundle()
    if not bundle:
        bundle = await find("keyword")
    if not bundle:
        return SlotOutcome(slot, MISSING, reason=NO_EVIDENCE)
    return await _extract_and_save(scope, slot, bundle)


async def _model_rules(scope: Scope, current: dict[str, RuleVersion]) -> list[uuid.UUID]:
    """Rules of the model side, from the model cell mappings (D-43 (2)). A new rule version is
    made when the mapping, its cell value or its status changed since this run's last pass."""
    ids: list[uuid.UUID] = []
    for spec in await model_rule_specs(
        scope.session,
        scope.config,
        project_id=scope.project_id,
        run_id=scope.run_id,
        input_set_id=scope.input_set_id,
    ):
        old = current.get(spec.slot_key)
        if old is not None and same_rule(old, spec):
            ids.append(old.id)
            continue
        row = new_rule(
            spec,
            project_id=scope.project_id,
            run_id=scope.run_id,
            input_set_id=scope.input_set_id,
            supersedes=old,
        )
        scope.session.add(row)
        await scope.session.flush()
        ids.append(row.id)
    return ids


async def _retry_missing_type(scope: Scope, outcome: SlotOutcome) -> SlotOutcome:
    """Coverage re-search (03 §4.5 last lines): the type's own words, keywords only."""
    slot = outcome.slot
    query = type_phrase(slot.clause_type)
    if query == slot.query or not scope.version_ids:  # already tried, or nothing to search
        return outcome
    bundle = await build_bundle(
        scope.session,
        scope.embedder_factory(),
        slot,
        project_id=scope.project_id,
        version_ids=scope.version_ids,
        reference_date=scope.reference_date,
        mode="keyword",
        query=query,
    )
    return await _extract_and_save(scope, slot, bundle) if bundle else outcome


def _coverage(
    outcomes: list[SlotOutcome],
    labelled: dict[str, list[Clause]],
    always: Collection[str],
    reference: Collection[str] = (),
) -> dict[str, Any]:
    by_type: dict[str, Any] = {}
    for outcome in outcomes:
        entry = by_type.setdefault(
            outcome.slot.clause_type,
            {
                "always_extract": outcome.slot.clause_type in always,
                "labelled_clauses": len(labelled.get(outcome.slot.clause_type, [])),
                "slots": [],
            },
        )
        entry["slots"].append(
            {
                "slot_key": outcome.slot.slot_key,
                "status": outcome.status,
                "rule_version_id": str(outcome.rule_version_id)
                if outcome.rule_version_id
                else None,
                # `reference_only` is a reason code, so the API shape stays as it is (D-54).
                "reason": outcome.reason
                or (
                    REFERENCE_ONLY
                    if outcome.has_rule and outcome.slot.slot_key in reference
                    else None
                ),
                "reference_only": outcome.slot.slot_key in reference,
                # compare drops the finding row of a type nothing was found for (D-43 (4)).
                "synthetic": outcome.slot.synthetic,
            }
        )
    for entry in by_type.values():
        entry["has_rule"] = any(s["rule_version_id"] for s in entry["slots"])
        entry["missing"] = not entry["has_rule"]
        entry["confirmed_absent"] = False
    return by_type


async def _write_coverage(
    scope: Scope, outcomes: list[SlotOutcome], labelled: dict[str, list[Clause]], *, ask: bool
) -> None:
    reference = {o.slot.slot_key for o in outcomes if is_reference_only(o.slot, scope.config)}
    by_type = _coverage(outcomes, labelled, scope.clause_types.always_extract, reference)
    confirmed: set[str] = set()
    if ask:
        # A reviewer already confirmed "no such clause" for these very document versions.
        confirmed = await missing_types.confirmed_types(
            scope.session,
            scope.project_id,
            await missing_types.document_set_hash(scope.session, scope.run_id, scope.input_set_id),
        )
    for clause_type, entry in by_type.items():
        entry["confirmed_absent"] = entry["missing"] and clause_type in confirmed
    for old in await scope.session.scalars(
        select(CoverageReport).where(
            CoverageReport.run_id == scope.run_id,
            CoverageReport.input_set_id == scope.input_set_id,
        )
    ):
        await scope.session.delete(old)
    scope.session.add(
        CoverageReport(
            run_id=scope.run_id,
            input_set_id=scope.input_set_id,
            slot_template_version=str(scope.config.slots_version),
            by_type=by_type,
        )
    )
    if not ask:
        return
    asked = {
        (r.impact or {}).get("clause_type")
        for r in await scope.session.scalars(
            select(ReviewRequest).where(
                ReviewRequest.run_id == scope.run_id,
                ReviewRequest.input_set_id == scope.input_set_id,
                ReviewRequest.kind == ReviewRequestKind.MISSING_TYPE.value,
            )
        )
    }
    for clause_type, entry in by_type.items():
        if entry["missing"] and not entry["confirmed_absent"] and clause_type not in asked:
            scope.session.add(
                ReviewRequest(
                    run_id=scope.run_id,
                    input_set_id=scope.input_set_id,
                    kind=ReviewRequestKind.MISSING_TYPE.value,
                    target_id=None,
                    why=NO_EVIDENCE,
                    options=None,
                    impact={"clause_type": clause_type, "always_extract": entry["always_extract"]},
                    status=REQUEST_PENDING,
                )
            )


async def run(state: RunState) -> dict[str, Any]:
    sessions, deps = get_sessions(), get_deps()
    run_id = uuid.UUID(state["run_id"])
    input_set_id = uuid.UUID(state["input_set_id"])
    clauses_prep = (state.get("prep") or {}).get("clauses")
    clauses_failed = clauses_prep is not None and clauses_prep["status"] == "failed"
    tally = Tally()
    async with sessions() as session, session.begin():
        project = await session.get(Project, uuid.UUID(state["project_id"]))
        if project is None:
            raise LookupError(f"project {state['project_id']} not found")
        config = load_project(project.config_key)
        clause_types = load_clause_types()
        versions = await run_input_versions(session, run_id, input_set_id, TEXT_ROLES)
        version_ids = [v.id for _, v in versions]
        clause_rows = (
            (
                await session.scalars(
                    select(Clause).where(Clause.document_version_id.in_(version_ids))
                )
            ).all()
            if version_ids
            else []
        )
        evidence_by_hash: dict[str, str] = {}
        for c in clause_rows:
            evidence_by_hash.setdefault(
                c.text_hash, clause_evidence_id(c.document_version_id, c.clause_no)
            )
        scope = Scope(
            session=session,
            # Looked up on the first search: a run with no text documents never searches.
            embedder_factory=deps.need_embedder,
            config=config,
            clause_types=clause_types,
            project_id=project.id,
            run_id=run_id,
            input_set_id=input_set_id,
            reference_date=dt.date.fromisoformat(state["reference_date"]),
            # Versions without clauses (a failed or skipped index) give nothing to search.
            version_ids=sorted({c.document_version_id for c in clause_rows}),
            current_hashes={c.text_hash for c in clause_rows},
            evidence_by_hash=evidence_by_hash,
            llm_ctx_factory=lambda: deps.llm_context(run_id, NODE),
            tally=tally,
        )
        labelled = await labelled_clauses(session, version_ids)
        slots = build_slot_set(config, clause_types, set(labelled))
        rules = await _latest_rules(scope)

        outcomes: list[SlotOutcome] = []
        for slot in slots:
            current = rules.get(slot.slot_key)
            is_human = current is not None and current.author.startswith(HUMAN_AUTHOR_PREFIX)
            outcomes.append(
                await _resolve_slot(
                    scope,
                    slot,
                    human=current if is_human else None,
                    existing=None if is_human else current,
                    clauses_failed=clauses_failed,
                    labelled=labelled.get(slot.clause_type, []),
                )
            )
        if not clauses_failed:
            outcomes = [
                await _retry_missing_type(scope, o)
                if o.status == MISSING and not _type_has_rule(o, outcomes)
                else o
                for o in outcomes
            ]
        else:
            tally.warn(PREP_CLAUSES_FAILED, "clause indexing failed; rules depend on it")
        await _write_coverage(scope, outcomes, labelled, ask=not clauses_failed)
        model_rule_ids = await _model_rules(scope, rules)

    partial = clauses_failed or any(o.status == FAILED for o in outcomes)
    result: PrepResult = {
        "status": "partial" if partial else "ok",
        "reason": PREP_CLAUSES_FAILED if clauses_failed else (LLM_FAILED if partial else None),
        "work": tally.work,
        "reuse": tally.reuse,
    }
    return {
        "rule_version_ids": [
            # A reference-only rule stays in the table and the coverage report, but no verdict,
            # gate count or report reads it (D-54).
            *(
                str(o.rule_version_id)
                for o in outcomes
                if o.rule_version_id and not is_reference_only(o.slot, config)
            ),
            *map(str, model_rule_ids),
        ],
        "prep": {PREP_KEY: result},
        "warnings": tally.warnings,
    }


def _type_has_rule(outcome: SlotOutcome, outcomes: list[SlotOutcome]) -> bool:
    return any(o.has_rule for o in outcomes if o.slot.clause_type == outcome.slot.clause_type)
