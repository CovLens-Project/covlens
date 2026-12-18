"""What a draft may say and how it is checked, shared by `draft`, `publish_gate`, `publish`.

The basis (per finding: facts, evidence ids, causes, decisions) is read from DB rows. The same
function validates a freshly generated draft and a stored one a person edited, so the gate
never trusts a saved `validation` column: it recomputes (03 §4.8, SR-25).
"""

import datetime as dt
import hashlib
import json
import uuid
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models import (
    CalcRecord,
    Explanation,
    Finding,
    Hypothesis,
    ReportDraft,
    ReviewDecision,
    ReviewRequest,
    RuleVersion,
)
from covlens.domain.draft_checks import (
    DraftIssueOut,
    DraftSections,
    find_code_tokens,
    make_issue,
)
from covlens.domain.names_ko import fact_name, formula_name
from covlens.domain.types import EvidenceKind, HypothesisOutcome
from covlens.llm.explain import (
    DecisionNote,
    EvidenceRef,
    Fact,
    FindingSummary,
    HypothesisResult,
    load_forbidden_phrases,
    validate_draft,
)
from covlens.llm.schemas import DraftParagraphs, DraftSentence

_MAX_DEPTH = 3


@dataclass
class ItemBasis:
    summary: FindingSummary
    refs: list[EvidenceRef]
    hypotheses: list[HypothesisResult]
    decisions: list[DecisionNote]
    allowed: list[Decimal | dt.date]
    finding_id: uuid.UUID
    verdict: str
    reason_codes: list[str]
    next_test_date: dt.date | None


@dataclass
class DraftBasis:
    items: dict[str, ItemBasis] = field(default_factory=dict)
    run_dates: list[dt.date] = field(default_factory=list)

    @property
    def run_evidence_ids(self) -> set[str]:
        return {r.evidence_id for item in self.items.values() for r in item.refs}

    def allowed_for(self, item_key: str | None) -> list[Decimal | dt.date]:
        item = self.items.get(item_key) if item_key is not None else None
        if item is not None:
            return item.allowed
        # A paragraph a person added may talk about any finding of the run.
        merged: list[Decimal | dt.date] = list(self.run_dates)
        for it in self.items.values():
            merged += it.allowed
        return merged

    def labels_for(self, item_key: str | None) -> list[str]:
        """Evidence labels shown as they are (titles, clause numbers, cells), not codes."""
        item = self.items.get(item_key) if item_key is not None else None
        items = [item] if item is not None else list(self.items.values())
        return [r.label for it in items for r in it.refs if r.label]

    def fingerprint(self) -> str:
        body = [
            {
                "k": key,
                "verdict": it.verdict,
                "codes": it.reason_codes,
                "facts": [f.model_dump() for f in it.summary.facts],
                "refs": sorted(r.evidence_id for r in it.refs),
                "unexplained": it.summary.unexplained,
                "hyp": [h.model_dump(mode="json") for h in it.hypotheses],
                "decisions": [d.model_dump() for d in it.decisions],
            }
            for key, it in sorted(self.items.items())
        ]
        text = json.dumps(body, sort_keys=True, ensure_ascii=False, default=str)
        return hashlib.sha256(text.encode()).hexdigest()


def _dec(value: object) -> Decimal | None:
    if isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def _date(value: object) -> dt.date | None:
    if isinstance(value, dt.date):
        return value
    if isinstance(value, str) and len(value) == 10:
        try:
            return dt.date.fromisoformat(value)
        except ValueError:
            return None
    return None


def _leaves(prefix: str, value: Any, depth: int = 0) -> list[tuple[str, Any]]:
    """Scalar leaves of a JSON-like value, labelled by their path."""
    if isinstance(value, dict):
        if depth >= _MAX_DEPTH:
            return []
        out: list[tuple[str, Any]] = []
        for key, inner in value.items():
            if key in ("calc", "inputs", "intermediates"):  # records are read as rows instead
                continue
            out += _leaves(f"{prefix}.{key}", inner, depth + 1)
        return out
    if isinstance(value, list):
        return []
    return [(prefix, value)]


# Units a sentence shows after a number (I-53). Calc results carry none, so their names say it
# (the suffix rule the screen uses too, frontend lib/format.ts); stored unit codes are put in
# the reader's words so the model copies "152일", not "152 days".
_NAME_UNITS: tuple[tuple[str, str], ...] = (
    ("_mwh", "MWh"),
    ("_mw", "MW"),
    ("_pct", "%"),
    ("_days", "일"),
    ("_hours", "시간"),
    ("_months", "개월"),
    ("_years", "년"),
)
_UNIT_WORDS: dict[str, str] = {
    "days": "일",
    "day": "일",
    "hours": "시간",
    "hour": "시간",
    "h": "시간",
    "months": "개월",
    "years": "년",
    "percent": "%",
    "pct": "%",
}
_SPAN_UNITS = frozenset({"일", "시간", "개월", "년"})


def unit_of_name(name: str) -> str:
    leaf = name.rsplit(".", 1)[-1].lower()
    return next((unit for suffix, unit in _NAME_UNITS if leaf.endswith(suffix)), "")


def unit_word(unit: object) -> str:
    text = str(unit or "").strip()
    return _UNIT_WORDS.get(text.lower(), text)


def _item_unit(finding: Finding, records: list[CalcRecord]) -> str:
    """Unit of the item's compared value, its threshold and the model/contract values.

    The finding blocks store none (only the margin has one). A calc output named *_pct equal to
    the compliance value says the item is a percentage; a margin counted in days or hours says
    the value is that span (a COD delay of 152 days has the margin -152 days). Otherwise nothing
    is guessed and the sentence carries no unit, as before.
    """
    block = finding.compliance if isinstance(finding.compliance, dict) else {}
    value = _dec(block.get("value"))
    if value is not None:
        for record in records:
            for key, raw in (record.result.get("results") or {}).items():
                if unit_of_name(key) == "%" and _dec(raw) == value:
                    return "%"
    margin = block.get("margin")
    if isinstance(margin, dict) and unit_word(margin.get("unit")) in _SPAN_UNITS:
        return unit_word(margin.get("unit"))
    return ""


def _collect(
    finding: Finding,
    records: list[CalcRecord],
    rule: RuleVersion | None,
) -> tuple[list[Fact], list[Decimal | dt.date]]:
    """Facts for the model and the numbers and dates a sentence may show (rule 1)."""
    facts: list[Fact] = []
    allowed: list[Decimal | dt.date] = []

    def add(label: str, raw: Any, unit: str = "") -> None:
        name, meaning = fact_name(label)
        day = _date(raw)
        if day is not None:
            allowed.append(day)
            facts.append(
                Fact(
                    label=label,
                    value=day.isoformat(),
                    unit="",
                    name_ko=name,
                    description_ko=meaning,
                )
            )
            return
        number = _dec(raw)
        if number is None:
            return
        allowed.extend([number, abs(number)])
        facts.append(
            Fact(label=label, value=str(raw), unit=unit, name_ko=name, description_ko=meaning)
        )

    for record in records:
        for key, raw in (record.result.get("results") or {}).items():
            for label, leaf in _leaves(f"{record.formula_id}.{key}", raw):
                add(label, leaf, unit_of_name(label))
    item_unit = _item_unit(finding, records)
    for name in ("consistency", "compliance", "deviation"):
        block = getattr(finding, name)
        if isinstance(block, dict):
            block_unit = unit_word(block.get("unit")) or item_unit
            for label, leaf in _leaves(name, block):
                if label.endswith(".unit"):
                    continue
                unit = block_unit
                parent = label.rsplit(".", 1)[0]
                if parent != name:  # a nested quantity such as the margin names its own unit
                    inner = block.get(parent.split(".", 1)[1])
                    if isinstance(inner, dict) and inner.get("unit"):
                        unit = unit_word(inner.get("unit"))
                add(label, leaf, unit)
    if rule is not None and isinstance(rule.threshold, dict):
        unit = unit_word(rule.threshold.get("unit")) or item_unit
        for part in ("value", "upper"):
            if rule.threshold.get(part) is not None:
                add(f"rule.threshold.{part}", rule.threshold[part], unit)
    if finding.next_test_date is not None:
        add("next_test_date", finding.next_test_date)
    return facts, allowed


def _ref_label(evidence: dict[str, Any]) -> str:
    for key in ("clause_no", "document_title", "cell", "row"):
        if evidence.get(key) not in (None, ""):
            return str(evidence[key])
    return ""


def _refs(finding: Finding, records: list[CalcRecord]) -> list[EvidenceRef]:
    refs: list[EvidenceRef] = []
    seen: set[str] = set()
    for evidence in finding.evidence or []:
        evidence_id, kind = evidence.get("evidence_id"), evidence.get("kind")
        if not evidence_id or evidence_id in seen or kind not in {k.value for k in EvidenceKind}:
            continue
        seen.add(evidence_id)
        refs.append(
            EvidenceRef(
                evidence_id=evidence_id, kind=EvidenceKind(kind), label=_ref_label(evidence)
            )
        )
    for record in records:
        evidence_id = f"calc:{record.id}"
        refs.append(
            EvidenceRef(
                evidence_id=evidence_id,
                kind=EvidenceKind.CALC,
                label=formula_name(record.formula_id),
            )
        )
    return refs


async def load_basis(
    session: AsyncSession,
    *,
    run_id: uuid.UUID,
    input_set_id: uuid.UUID,
    reference_date: dt.date,
    period: tuple[dt.date, dt.date],
) -> DraftBasis:
    findings = list(
        await session.scalars(
            select(Finding)
            .where(Finding.run_id == run_id, Finding.input_set_id == input_set_id)
            .order_by(Finding.item_key)
        )
    )
    ids = [f.id for f in findings]
    rule_ids = {f.rule_version_id for f in findings if f.rule_version_id is not None}
    rules = {
        r.id: r
        for r in (
            await session.scalars(select(RuleVersion).where(RuleVersion.id.in_(rule_ids)))
            if rule_ids
            else []
        )
    }
    records: dict[uuid.UUID, list[CalcRecord]] = {i: [] for i in ids}
    explanations: dict[uuid.UUID, Explanation] = {}
    hypotheses: dict[uuid.UUID, list[Hypothesis]] = {}
    if ids:
        for record in await session.scalars(
            select(CalcRecord)
            .where(CalcRecord.finding_id.in_(ids))
            .order_by(CalcRecord.created_at, CalcRecord.id)
        ):
            records[record.finding_id].append(record)
        for row in await session.scalars(
            select(Explanation).where(Explanation.finding_id.in_(ids))
        ):
            explanations[row.finding_id] = row
        by_explanation = {e.id: e.finding_id for e in explanations.values()}
        if by_explanation:
            for hyp in await session.scalars(
                select(Hypothesis)
                .where(Hypothesis.explanation_id.in_(list(by_explanation)))
                .order_by(Hypothesis.created_at, Hypothesis.id)
            ):
                hypotheses.setdefault(by_explanation[hyp.explanation_id], []).append(hyp)

    # A decision belongs to the findings that rest on the rule it was about.
    rows = await session.execute(
        select(ReviewDecision, ReviewRequest.target_id)
        .join(ReviewRequest, ReviewRequest.id == ReviewDecision.request_id)
        .where(ReviewDecision.run_id == run_id)
        .order_by(ReviewDecision.created_at, ReviewDecision.id)
    )
    by_rule: dict[uuid.UUID, list[ReviewDecision]] = {}
    for decision, target in rows:
        if target is not None:
            by_rule.setdefault(target, []).append(decision)

    basis = DraftBasis(run_dates=[reference_date, *period])
    for finding in findings:
        rule = rules.get(finding.rule_version_id) if finding.rule_version_id else None
        facts, allowed = _collect(finding, records[finding.id], rule)
        explanation = explanations.get(finding.id)
        summary = FindingSummary(
            item_key=finding.item_key,
            verdict=finding.verdict,
            reason_codes=list(finding.reason_codes),
            facts=facts,
            unexplained=bool(explanation and explanation.unexplained),
        )
        results = [
            HypothesisResult(
                statement=h.text,
                outcome=HypothesisOutcome(h.outcome),
                evidence_ids=[e["evidence_id"] for e in (h.evidence or [])],
            )
            for h in hypotheses.get(finding.id, [])
        ]
        notes = [
            DecisionNote(item_key=finding.item_key, decision=d.action, reason=d.reason)
            for d in (by_rule.get(finding.rule_version_id) if finding.rule_version_id else None)
            or []
        ]
        basis.items[finding.item_key] = ItemBasis(
            summary=summary,
            refs=_refs(finding, records[finding.id]),
            hypotheses=results,
            decisions=notes,
            allowed=[*allowed, reference_date, *period],
            finding_id=finding.id,
            verdict=finding.verdict,
            reason_codes=list(finding.reason_codes),
            next_test_date=finding.next_test_date,
        )
    return basis


def issues_of(sections: DraftSections, basis: DraftBasis) -> list[DraftIssueOut]:
    """The checks of 03 §4.8 over every sentence, with the paragraph numbers of `sections`."""
    known = basis.run_evidence_ids
    phrases = load_forbidden_phrases()
    out: list[DraftIssueOut] = []
    for p, paragraph in enumerate(sections.paragraphs):
        if not paragraph.sentences:
            out.append(make_issue("paragraph_empty", p))
            continue
        # model_construct: a person's edit may leave a sentence without evidence, which the
        # LLM schema would refuse to build; that is exactly what the check must report.
        body = DraftParagraphs.model_construct(
            paragraphs=[
                [
                    DraftSentence.model_construct(sentence=s.sentence, evidence_ids=s.evidence_ids)
                    for s in paragraph.sentences
                ]
            ]
        )
        for issue in validate_draft(body, known, basis.allowed_for(paragraph.item_key), phrases):
            out.append(make_issue(issue.kind, p, issue.sentence, issue.detail))
        labels = basis.labels_for(paragraph.item_key)
        for s, sentence in enumerate(paragraph.sentences):
            out += [
                make_issue("code_token", p, s, t)
                for t in find_code_tokens(sentence.sentence, labels)
            ]
    return out


def feedback_lines(issues: list[DraftIssueOut]) -> list[str]:
    """What the one regeneration is told (English: the prompt's language)."""
    return [
        f"sentence {(i.sentence or 0) + 1}: {i.code}"
        + (f" ({i.detail})" if i.detail else "")
        + (
            " - use the Korean name given in the input, never the code"
            if i.code == "code_token"
            else ""
        )
        for i in issues
    ]


async def latest_draft(
    session: AsyncSession, run_id: uuid.UUID, input_set_id: uuid.UUID | None = None
) -> ReportDraft | None:
    query = select(ReportDraft).where(ReportDraft.run_id == run_id)
    if input_set_id is not None:
        query = query.where(ReportDraft.input_set_id == input_set_id)
    return (await session.scalars(query.order_by(ReportDraft.version.desc()).limit(1))).first()
