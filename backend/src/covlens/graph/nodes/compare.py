"""Node `compare` (03 §4.6): per rule, read the inputs, run `calc` and `judge`, write findings.

The assembly lives in `graph/compare_core.py` (pure, shared with the golden tests). This node
reads rows, fills the fact objects, and stores the findings and their calc records for this
input set. It uses no LLM: every number comes from `calc` and every verdict from `judge`.
"""

import datetime as dt
import uuid
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from covlens.db.models import (
    CalcRecord,
    ChecklistItem,
    Clause,
    ClauseTranslation,
    CoverageReport,
    Document,
    DocumentVersion,
    Explanation,
    Finding,
    FollowUp,
    Hypothesis,
    InterpretationResult,
    Project,
    Publication,
    Question,
    ReportDraft,
    RuleVersion,
    WatchlistProposal,
)
from covlens.domain.config import ProjectConfig, load_project
from covlens.domain.formulas import CalcResult
from covlens.domain.reason_codes import ReasonCode
from covlens.domain.types import RuleStatus, TranslationStatus
from covlens.graph.compare_core import (
    PRIMARY_RESULT,
    Assessment,
    AvailabilityFacts,
    CheckContext,
    CodFacts,
    OutageFacts,
    OutageTreatment,
    RuleGroup,
    RuleSpec,
    SubitemFacts,
    aggregate_status,
    assess_availability,
    assess_cod,
    assess_missing_slot,
    assess_outage,
    assess_rejected,
    assess_sibling_xref,
    assess_subitem,
    assess_unusable,
    exclusion_for,
    group_rules,
    wants_explanation,
)
from covlens.graph.cross_references import SiblingCrossReference, load_sibling_cross_references
from covlens.graph.deps import get_sessions
from covlens.graph.prep_inputs import ACTUALS_ROLE, run_input_versions
from covlens.graph.state import RunState
from covlens.ingest.actuals import METRIC_ACTUAL_COD, METRIC_CONTRACT_COD
from covlens.tools.actuals import OutageSummary, Period, outage_summary, query_actuals
from covlens.tools.model_cell import CellAvailability, CellValue, get_model_cell
from covlens.tools.search import InvalidEvidenceIdError, parse_evidence_id

NODE = "compare"
STAGE = 2
MODEL_METRIC = "availability_pct"
_PERCENT_UNITS = {"%", "pct", "percent"}

__all__ = [
    "calc_row",
    "check_context",
    "read_availability_facts",
    "read_cod_facts",
    "read_subitem_facts",
    "rule_spec",
    "run",
    "run_outage_treatment",
]


@dataclass
class Item:
    item_key: str
    lead: RuleSpec | None
    assessment: Assessment
    evidence: list[dict[str, Any]] = field(default_factory=list)
    subitems: list[tuple[str, Assessment, list[dict[str, Any]]]] = field(default_factory=list)


def treatment_assessment(outage_id: str, ctx: CheckContext, rules: list[RuleSpec]) -> Assessment:
    """A notice-only outage as a sub-item: it stays in the total and a person decides."""
    treatment = assess_outage(
        OutageFacts(outage_id=outage_id, claims_exclusion=True, has_approval=False), ctx, rules
    )
    return Assessment(judge_input=treatment.judge_input, result=treatment.result)


def run_outage_treatment(case: dict[str, Any], outage_id: str) -> OutageTreatment:
    """CASE JSON outage -> treatment through the same function the node uses."""
    outage = next(o for o in case["outages"] if o["outage_id"] == outage_id)
    approved = bool(outage.get("approval_doc"))
    claims = outage.get("claimed_exclusion", "none") != "none"
    ctx = CheckContext(
        as_of=dt.date.fromisoformat(case["as_of"]),
        period_end=dt.date.fromisoformat(case["relevant_year"]["end"]),
    )
    return assess_outage(
        OutageFacts(outage_id=outage_id, claims_exclusion=claims, has_approval=approved),
        ctx,
        # The treatment leans on the rule that makes outages count at all; none is needed to
        # tell an approved outage from a notice-only one, so the item relies on the approval.
        [],
    )


# --- reading inputs --------------------------------------------------------------------------


def rule_spec(row: RuleVersion) -> RuleSpec:
    threshold = row.threshold if isinstance(row.threshold, dict) else {}
    return RuleSpec(
        rule_id=str(row.id),
        slot_key=row.slot_key,
        metric=row.metric,
        formula_id=row.formula_id or None,
        threshold=threshold.get("value"),
        unit=threshold.get("unit") or "",
        period=row.period,
        status=RuleStatus(row.status),
        evidence_ids=list(row.evidence_ids),
    )


def _date(text: str | None) -> dt.date | None:
    try:
        return dt.date.fromisoformat(text) if text else None
    except ValueError:
        return None


def _model_ratio(cell: CellValue) -> Decimal | None:
    if cell.availability != CellAvailability.OK or not isinstance(cell.value, Decimal):
        return None
    pct = (cell.unit or "").strip().lower() in _PERCENT_UNITS
    return cell.value / 100 if pct else cell.value


async def _has_actuals(session: AsyncSession, run_id: uuid.UUID, input_set: uuid.UUID) -> bool:
    return bool(await run_input_versions(session, run_id, input_set, [ACTUALS_ROLE]))


async def read_availability_facts(
    session: AsyncSession,
    *,
    group: RuleGroup,
    project: Project,
    config: ProjectConfig,
    ids: tuple[uuid.UUID, uuid.UUID],
    period: Period,
    model_failed: bool,
    actuals_failed: bool,
) -> tuple[AvailabilityFacts, OutageSummary | None, CellValue | None]:
    run_id, input_set = ids
    missing: list[str] = []
    summary: OutageSummary | None = None
    if actuals_failed or not await _has_actuals(session, run_id, input_set):
        missing.append("actuals")
    else:
        summary = await session.run_sync(lambda s: outage_summary(s, input_set, period))
        if summary.unknown_energy_outage_ids:
            missing.append("outage_energy")
    model_rule = next(
        (r for r in group.rules if r.formula and r.formula[0].endswith("model_deviation")), None
    )
    cell: CellValue | None = None
    ratio: Decimal | None = None
    if model_rule is not None:
        if model_failed:
            missing.append("fin_model")
        else:
            metric = model_rule.metric or MODEL_METRIC
            cell = await session.run_sync(lambda s: get_model_cell(s, input_set, metric))
            ratio = _model_ratio(cell)
            if ratio is None:
                missing.append("fin_model")
    capacity = project.capacity_value if (project.capacity_unit or "").upper() == "MW" else None
    hours = config.licence_parameters.get("hours_per_relevant_year")
    facts = AvailabilityFacts(
        rated_capacity_mw=capacity,
        hours_in_relevant_year=hours,
        outages=list(summary.outages) if summary else [],
        model_ratio=ratio,
        model_pending=cell is not None and cell.pending_approval,
        missing_inputs=missing,
    )
    return facts, summary, cell


async def read_cod_facts(
    session: AsyncSession,
    *,
    group: RuleGroup,
    input_set: uuid.UUID,
    period: Period,
    actuals_failed: bool,
) -> CodFacts:
    if actuals_failed:
        return CodFacts(contract_cod=None, actual_cod=None, missing_inputs=["actuals"])

    def read(s: Session, metric: str) -> dt.date | None:
        value = query_actuals(s, input_set, metric, period).value
        return value if isinstance(value, dt.date) else None

    contract = await session.run_sync(lambda s: read(s, METRIC_CONTRACT_COD))
    if contract is None and group.primary is not None:
        # The contract clause may state the date itself; signed terms win when present.
        contract = _date(group.primary.threshold)
    actual = await session.run_sync(lambda s: read(s, METRIC_ACTUAL_COD))
    return CodFacts(contract_cod=contract, actual_cod=actual)


async def read_subitem_facts(
    session: AsyncSession,
    *,
    config: ProjectConfig,
    run_id: uuid.UUID,
    input_set: uuid.UUID,
) -> list[tuple[SubitemFacts, list[dict[str, Any]]]]:
    """Per configured sub-item of the check item: is a document of the role in this run's
    inputs (D-56 (1)), with document evidence for it. Evidence is empty when none is."""
    out: list[tuple[SubitemFacts, list[dict[str, Any]]]] = []
    for sub in config.subitems.get(config.check_item, []):
        versions = await run_input_versions(session, run_id, input_set, [sub.needs_role.value])
        evidence: list[dict[str, Any]] = []
        for _, version in versions:
            document = await session.get(Document, version.document_id)
            evidence.append(
                {
                    "kind": "document",
                    "evidence_id": f"doc:{version.id}",
                    "document_title": document.title if document else "",
                    "role": sub.needs_role.value,
                    "is_mock": bool(version.is_mock),
                }
            )
        facts = SubitemFacts(
            key=sub.key,
            needs_role=sub.needs_role.value,
            present=bool(versions),
            evidence_ids=[e["evidence_id"] for e in evidence],
        )
        out.append((facts, evidence))
    return out


# --- evidence and rows -----------------------------------------------------------------------


async def _clause_evidence(session: AsyncSession, evidence_ids: list[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for evidence_id in evidence_ids:
        try:
            version_id, clause_no = parse_evidence_id(evidence_id)
        except InvalidEvidenceIdError:
            continue
        row = (
            await session.execute(
                select(Clause, DocumentVersion.version_label, Document.title)
                .join(DocumentVersion, DocumentVersion.id == Clause.document_version_id)
                .join(Document, Document.id == DocumentVersion.document_id)
                .where(Clause.document_version_id == version_id, Clause.clause_no == clause_no)
            )
        ).first()
        if row is None:
            continue
        clause, label, title = row
        translation = (
            await session.execute(
                select(ClauseTranslation.text, ClauseTranslation.status).where(
                    ClauseTranslation.text_hash == clause.text_hash,
                    ClauseTranslation.target_lang == "ko",
                    ClauseTranslation.status == TranslationStatus.DONE.value,
                )
            )
        ).first()
        out.append(
            {
                "kind": "clause",
                "evidence_id": evidence_id,
                "document_title": title,
                "version_label": label,
                "clause_no": clause.clause_no,
                "page": clause.page_from,
                "excerpt": clause.text[:600],
                "translation_ko": translation[0] if translation else None,
                "translation_status": translation[1] if translation else "pending",
            }
        )
    return out


def _cell_evidence(cell: CellValue, is_mock: bool) -> dict[str, Any] | None:
    if cell.availability != CellAvailability.OK or cell.sheet is None or cell.cell is None:
        return None
    value = float(cell.value) if isinstance(cell.value, Decimal) else None
    return {
        "kind": "model_cell",
        "evidence_id": f"cell:{cell.document_version_id}:{cell.sheet}!{cell.cell}",
        "sheet": cell.sheet,
        "cell": cell.cell,
        "value": value,
        "model_version": cell.version_label,
        "is_mock": is_mock,
    }


def _jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    return value


def _primary_number(result: CalcResult) -> float:
    """The API contract carries one number per record; flags count as 1/0, dates as ordinals."""
    value = (
        result.result[PRIMARY_RESULT.get(result.formula_id, "")]
        if (PRIMARY_RESULT.get(result.formula_id) in result.result)
        else next(iter(result.result.values()))
    )
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, dt.date):
        return float(value.toordinal())
    return float(value)


def calc_row(finding_id: uuid.UUID, record: CalcResult) -> CalcRecord:
    numeric: list[dict[str, Any]] = []
    for name, raw in record.inputs.items():
        if raw is None or isinstance(raw, bool | list | dict):
            continue
        try:
            numeric.append({"name": name, "value": float(Decimal(str(raw)))})
        except (InvalidOperation, ValueError):
            continue
    return CalcRecord(
        finding_id=finding_id,
        formula_id=record.formula_id,
        formula_version=str(record.formula_version),
        inputs=numeric,
        intermediates={
            "inputs": _jsonable(record.inputs),
            "intermediates": _jsonable(record.intermediates),
        },
        result={"value": _primary_number(record), "results": _jsonable(record.result)},
    )


class PublishedFindingError(RuntimeError):
    """Recompute would delete findings that a publication or a follow-up already rests on."""


async def _drop_findings(
    session: AsyncSession, run_id: uuid.UUID, input_set: uuid.UUID, stale: list[Finding]
) -> None:
    """Delete findings of an earlier round together with the rows that point at them.

    Children go first (FKs). What explain, review and draft wrote for the dropped item belongs
    to the round being replaced and is rebuilt for the new items. A published round is frozen:
    no graph edge re-enters compare after publish, so reaching it here is a bug to surface, not
    to paper over (03 §4.6).
    """
    ids = [f.id for f in stale]
    published = await session.scalar(
        select(Publication.id)
        .join(ReportDraft, ReportDraft.id == Publication.report_draft_id)
        .where(Publication.run_id == run_id, ReportDraft.input_set_id == input_set)
        .limit(1)
    )
    followed = await session.scalar(
        select(FollowUp.id).where(FollowUp.finding_id.in_(ids)).limit(1)
    )
    if published is not None or followed is not None:
        raise PublishedFindingError(
            f"run {run_id} input set {input_set}: refusing to drop {len(ids)} findings "
            "that belong to a published round"
        )
    explanation_ids = select(Explanation.id).where(Explanation.finding_id.in_(ids))
    await session.execute(delete(Hypothesis).where(Hypothesis.explanation_id.in_(explanation_ids)))
    await session.execute(delete(Question).where(Question.explanation_id.in_(explanation_ids)))
    await session.execute(delete(Explanation).where(Explanation.finding_id.in_(ids)))
    await session.execute(delete(ChecklistItem).where(ChecklistItem.finding_id.in_(ids)))
    await session.execute(delete(WatchlistProposal).where(WatchlistProposal.finding_id.in_(ids)))
    await session.execute(
        delete(InterpretationResult).where(InterpretationResult.finding_id.in_(ids))
    )
    await session.execute(delete(CalcRecord).where(CalcRecord.finding_id.in_(ids)))
    for old in stale:
        await session.delete(old)


async def _store(
    session: AsyncSession,
    run_id: uuid.UUID,
    input_set: uuid.UUID,
    rows: list[tuple[str, uuid.UUID | None, Assessment, list[dict[str, Any]]]],
) -> list[uuid.UUID]:
    """Upsert by item key so a re-run in the same input set adds no rows (03 §1)."""
    existing = {
        f.item_key: f
        for f in await session.scalars(
            select(Finding).where(Finding.run_id == run_id, Finding.input_set_id == input_set)
        )
    }
    ids: list[uuid.UUID] = []
    for key, rule_id, a, evidence in rows:
        finding = existing.pop(key, None)
        values: dict[str, Any] = {
            "rule_version_id": rule_id,
            "stage": STAGE,
            "verdict": a.result.verdict.value,
            "reason_codes": [c.value for c in a.result.reason_codes],
            "flags": [f.value for f in a.result.flags],
            "consistency": a.consistency,
            "compliance": a.compliance,
            "deviation": a.deviation,
            "evidence": evidence,
            "alert_policy_version": a.result.alert_policy_version,
        }
        rejected = ReasonCode.RULE_REJECTED in a.result.reason_codes
        if finding is None:
            finding = Finding(
                run_id=run_id, input_set_id=input_set, item_key=key, overridden_by_review=False,
                **values,
            )  # fmt: skip
            session.add(finding)
            await session.flush()
        else:
            for name, value in values.items():
                setattr(finding, name, value)
            # Explain recomputes these after this node; calc rows are replaced below.
            await session.execute(
                delete(InterpretationResult).where(InterpretationResult.finding_id == finding.id)
            )
            await session.execute(delete(CalcRecord).where(CalcRecord.finding_id == finding.id))
        if rejected:  # a person decided this; the screen shows it as such (D-39 (3))
            finding.overridden_by_review = True
        for record in a.calcs.values():
            session.add(calc_row(finding.id, record))
        ids.append(finding.id)
    if existing:  # items that no longer exist in this round
        await _drop_findings(session, run_id, input_set, list(existing.values()))
    await session.flush()
    return ids


async def sibling_xref_items(
    session: AsyncSession, groups: list[RuleGroup], ctx: CheckContext, skipped: set[int]
) -> list[Item]:
    """One undeterminable + human-check item per clause next to a basis clause whose stored
    cross-reference mismatches (D-56 (2)). Rules a person rejected and groups left out of
    this period are not basis for anything, so their neighbours are not looked at."""
    basis = [
        e
        for i, group in enumerate(groups)
        if i not in skipped
        for rule in group.rules
        if rule.status != RuleStatus.REJECTED
        for e in rule.evidence_ids
    ]
    items: list[Item] = []
    for found in await load_sibling_cross_references(session, list(dict.fromkeys(basis))):
        items.append(await _xref_item(session, found, ctx))
    return items


async def _xref_item(
    session: AsyncSession, found: SiblingCrossReference, ctx: CheckContext
) -> Item:
    evidence = await _clause_evidence(session, found.evidence_ids)
    notes = [
        {"written": f.written_reference, "suggested": f.suggested_reference} for f in found.findings
    ]
    for entry in evidence:
        entry["cross_references"] = notes
    return Item(
        f"xref:{found.clause_no}",
        None,
        assess_sibling_xref(found.evidence_ids, ctx),
        evidence,
    )


# --- the node --------------------------------------------------------------------------------


def _absent_type(slot: dict[str, Any]) -> bool:
    return bool(slot.get("synthetic")) and slot.get("reason") == "no_evidence"


def _item_keys(groups: list[RuleGroup]) -> dict[int, str]:
    seen: dict[str, int] = {}
    keys: dict[int, str] = {}
    for i, group in enumerate(groups):
        lead = group.lead
        base = f"{lead.slot_key}:{lead.metric}:{group.family or lead.formula_id or 'none'}"
        seen[base] = seen.get(base, 0) + 1
        keys[i] = base if seen[base] == 1 else f"{base}#{seen[base]}"
    return keys


def check_context(config: ProjectConfig, state: RunState) -> CheckContext:
    policy = config.alert_policy
    return CheckContext(
        as_of=dt.date.fromisoformat(state["reference_date"]),
        period_end=dt.date.fromisoformat(state["period"]["end"]),
        margin_caution_ratio=policy.margin_caution_ratio,
        material_deviation_ratio=policy.material_deviation_ratio,
        alert_policy_version=config.alert_policy_version,
    )


async def run(state: RunState) -> dict[str, Any]:
    sessions = get_sessions()
    run_id = uuid.UUID(state["run_id"])
    input_set = uuid.UUID(state["input_set_id"])
    prep = state.get("prep") or {}
    model_prep, actuals_prep = prep.get("model"), prep.get("actuals")
    model_failed = model_prep is not None and model_prep["status"] == "failed"
    actuals_failed = actuals_prep is not None and actuals_prep["status"] == "failed"
    start = dt.date.fromisoformat(state["period"]["start"])
    end = dt.date.fromisoformat(state["period"]["end"])
    period = Period(start=start, end=end)

    async with sessions() as session, session.begin():
        project = await session.get(Project, uuid.UUID(state["project_id"]))
        if project is None:
            raise LookupError(f"project {state['project_id']} not found")
        config = load_project(project.config_key)
        ctx = check_context(config, state)
        rule_ids = [uuid.UUID(i) for i in state.get("rule_version_ids") or []]
        rows = (
            list(await session.scalars(select(RuleVersion).where(RuleVersion.id.in_(rule_ids))))
            if rule_ids
            else []
        )
        by_spec_id = {str(r.id): r for r in rows}
        # Stable order: the slot order of the rule list in the state.
        order = {str(i): n for n, i in enumerate(rule_ids)}
        specs = sorted((rule_spec(r) for r in rows), key=lambda s: order[s.rule_id])

        items: list[Item] = []
        excluded: list[dict[str, Any]] = []
        groups = group_rules(specs)
        keys = _item_keys(groups) if groups else {}
        skipped_groups: set[int] = set()
        for i, group in enumerate(groups):
            lead = group.lead
            skip = exclusion_for(lead, start, end)
            if skip is not None:
                skipped_groups.add(i)
                reason, due = skip
                excluded.append(
                    {"title": lead.metric or lead.slot_key, "rule_titles": [],
                     "reason": reason.value, "due_date": due.isoformat()}
                )  # fmt: skip
                continue
            item = Item(keys[i], lead, assess_unusable(lead, ctx))
            ids = (run_id, input_set)
            if aggregate_status(group.rules) == RuleStatus.REJECTED:
                item.assessment = assess_rejected(group.rules, ctx)
            elif group.family == "vl.margin_to_min":
                facts, summary, cell = await read_availability_facts(
                    session, group=group, project=project, config=config, ids=ids,
                    period=period, model_failed=model_failed, actuals_failed=actuals_failed,
                )  # fmt: skip
                item.assessment = assess_availability(group, facts, ctx)
                if cell is not None:
                    version = await session.get(DocumentVersion, cell.document_version_id)
                    evidence = _cell_evidence(cell, bool(version and version.is_mock))
                    if evidence:
                        item.evidence.append(evidence)
                if summary is not None and item.assessment.calcs:
                    # Outages with a notice but no approval stay in the total; a person decides.
                    item.subitems = [
                        (oid, treatment_assessment(oid, ctx, group.rules), item.evidence)
                        for oid in summary.notice_only_outage_ids
                    ]
            elif group.family == "at.cod_delay_days":
                cod = await read_cod_facts(
                    session, group=group, input_set=input_set, period=period,
                    actuals_failed=actuals_failed,
                )  # fmt: skip
                item.assessment = assess_cod(group, cod, ctx)
                if item.assessment.calcs:  # a held COD item has nothing to hold a sub-item for
                    item.subitems = [
                        (facts.key, assess_subitem(facts, ctx, group.rules), evidence)
                        for facts, evidence in await read_subitem_facts(
                            session, config=config, run_id=run_id, input_set=input_set
                        )
                    ]
            for rule in group.rules:
                item.evidence.extend(await _clause_evidence(session, rule.evidence_ids))
            items.append(item)

        # Slots the coverage report found no rule for are undeterminable items (03 §4.5), except
        # a type that was extracted only because it always is and was not found: that is a
        # coverage matter (the report and a `missing_type` request), not a finding (D-43 (4)).
        report = await session.scalar(
            select(CoverageReport)
            .where(CoverageReport.run_id == run_id, CoverageReport.input_set_id == input_set)
            .order_by(CoverageReport.created_at.desc())
        )
        slot_status: dict[str, str | None] = {}
        for entry in (report.by_type if report else {}).values():
            for slot in entry["slots"]:
                if (
                    not slot["rule_version_id"]
                    and not _absent_type(slot)
                    and not slot.get("reference_only")  # no verdict reads it (D-54)
                ):
                    slot_status[slot["slot_key"]] = slot.get("reason")
        for slot_key in slot_status:
            items.append(Item(f"slot:{slot_key}", None, assess_missing_slot(ctx)))
        items.extend(await sibling_xref_items(session, groups, ctx, skipped_groups))

        stored: list[tuple[str, uuid.UUID | None, Assessment, list[dict[str, Any]]]] = []
        for item in items:
            rule_id = uuid.UUID(item.lead.rule_id) if item.lead else None
            if rule_id is not None and str(rule_id) not in by_spec_id:
                rule_id = None
            stored.append((item.item_key, rule_id, item.assessment, item.evidence))
            for sub_key, sub, sub_evidence in item.subitems:
                stored.append((f"{item.item_key}/{sub_key}", rule_id, sub, sub_evidence))
        finding_ids = await _store(session, run_id, input_set, stored)
        all_assessments = [a for _, _, a, _ in stored]

    return {
        "finding_ids": [str(i) for i in finding_ids],
        "needs_explain": wants_explanation(all_assessments),
        "step_summary": {"excluded": len(excluded), "excluded_items": excluded},
    }
