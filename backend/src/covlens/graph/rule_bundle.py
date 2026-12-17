"""Slot set and evidence bundle of `resolve_rules` (03 §4.5).

A slot is one place a rule can sit: a configured slot of the project, or one made for a clause
type that this document set contains (or that is always extracted) and no configured slot
covers. The bundle is the excerpt material one extraction reads: search hits, the clauses their
cross references point to, defined terms, and what a reviewer said about this slot before.
"""

import datetime as dt
import uuid
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models import Clause, ClauseLabel, ClauseRef
from covlens.domain.config import ClauseTypes, ProjectConfig
from covlens.domain.rule_checks import BundleItem
from covlens.domain.types import ClauseRefKind
from covlens.ingest.clauses import clause_evidence_id
from covlens.llm.rules import MAX_EVIDENCE_ITEMS, EvidenceItem
from covlens.search.embedder import Embedder
from covlens.search.hybrid import ClauseFilter, SearchMode
from covlens.tools import rules_memory
from covlens.tools.search import get_clause, search_clauses

NOT_APPLICABLE = "not_applicable"
SEARCH_K = 6  # leaves room under MAX_EVIDENCE_ITEMS for the clauses a reference points to
MAX_LABELLED = MAX_EVIDENCE_ITEMS


@dataclass(frozen=True)
class SlotSpec:
    slot_key: str
    clause_type: str
    query: str
    expected_metric: str | None = None
    expected_formula: str | None = None  # a formula id, resolved from the config's key
    # Made for a clause type that no configured slot covers; its evidence is the labelled clauses.
    synthetic: bool = False


@dataclass(frozen=True)
class BundleClause:
    evidence_id: str
    document_version_id: uuid.UUID
    clause_no: str
    text: str
    text_hash: str


@dataclass
class Bundle:
    clauses: list[BundleClause] = field(default_factory=list)
    defined_terms: dict[str, str] = field(default_factory=dict)
    prior_feedback: list[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.clauses)

    @property
    def evidence_ids(self) -> list[str]:
        return [c.evidence_id for c in self.clauses]

    @property
    def texts(self) -> dict[str, str]:
        return {c.evidence_id: c.text for c in self.clauses}

    def items(self) -> list[EvidenceItem]:
        return [
            EvidenceItem(evidence_id=c.evidence_id, text=c.text, label=c.clause_no)
            for c in self.clauses
        ]

    def conflict_items(self) -> list[BundleItem]:
        # One version per document in an input set, so the version id stands for the document.
        return [BundleItem(str(c.document_version_id), c.evidence_id, c.text) for c in self.clauses]


def type_phrase(clause_type: str) -> str:
    return clause_type.replace("_", " ")


def build_slot_set(
    config: ProjectConfig, clause_types: ClauseTypes, labelled_types: Collection[str]
) -> list[SlotSpec]:
    """Configured slots, then one slot per other type that was found or is always extracted."""
    slots = [
        SlotSpec(
            s.slot_key,
            s.clause_type,
            s.query,
            s.expected_metric,
            config.formulas[s.expected_formula] if s.expected_formula else None,
        )
        for s in config.slots
    ]
    covered = {s.clause_type for s in slots}
    wanted = (set(labelled_types) | set(clause_types.always_extract)) - {NOT_APPLICABLE}
    # Clause type order of the type list keeps the result stable between runs.
    slots.extend(
        SlotSpec(key, key, type_phrase(key), synthetic=True)
        for key in clause_types.keys
        if key in wanted and key not in covered
    )
    return slots


def is_reference_only(slot: SlotSpec, config: ProjectConfig) -> bool:
    """A slot no verdict reads: made for a labelled clause type, and neither a configured slot
    of the project nor tied to a check family (D-54). Its rule is recorded for the coverage
    report only, so it never costs a Sonnet call or a reviewer's time. A configured slot
    (VL, AT) is never reference-only."""
    if not slot.synthetic or slot.expected_formula is not None:
        return False
    return slot.clause_type not in {s.clause_type for s in config.slots}


async def labelled_clauses(
    session: AsyncSession, version_ids: Collection[uuid.UUID]
) -> dict[str, list[Clause]]:
    """Clauses of the input versions by clause type (labels from the model or a person)."""
    rows = await session.execute(
        select(ClauseLabel.label, Clause)
        .join(Clause, Clause.id == ClauseLabel.clause_id)
        .where(Clause.document_version_id.in_(list(version_ids)))
        .order_by(Clause.document_version_id, Clause.clause_no)
    )
    by_type: dict[str, list[Clause]] = {}
    for label, clause in rows.all():
        if label != NOT_APPLICABLE and clause not in by_type.setdefault(label, []):
            by_type[label].append(clause)
    return by_type


def _as_bundle_clause(clause: Clause) -> BundleClause:
    return BundleClause(
        evidence_id=clause_evidence_id(clause.document_version_id, clause.clause_no),
        document_version_id=clause.document_version_id,
        clause_no=clause.clause_no,
        text=clause.text,
        text_hash=clause.text_hash,
    )


async def _add_reference_context(session: AsyncSession, bundle: Bundle) -> None:
    """Definitions go to `defined_terms`; the clause a cross reference points to joins the
    evidence, so the model can see what the quote depends on."""
    known = set(bundle.evidence_ids)
    for source in list(bundle.evidence_ids):
        clause_id = await _clause_id(session, source)
        rows = await session.execute(
            select(ClauseRef, Clause)
            .join(Clause, Clause.id == ClauseRef.to_clause_id)
            .where(ClauseRef.from_clause_id == clause_id)
            .order_by(ClauseRef.to_clause_no)
        )
        for ref, target in rows.all():
            if ref.kind == ClauseRefKind.DEFINITION.value:
                term = ref.to_clause_no.partition(":")[2] or ref.to_clause_no
                bundle.defined_terms.setdefault(term, target.text)
            elif (
                ref.kind == ClauseRefKind.CROSS_REF.value
                and len(bundle.clauses) < MAX_EVIDENCE_ITEMS
            ):
                added = _as_bundle_clause(target)
                if added.evidence_id not in known:
                    known.add(added.evidence_id)
                    bundle.clauses.append(added)


async def _clause_id(session: AsyncSession, evidence_id: str) -> uuid.UUID | None:
    return (await get_clause(session, evidence_id)).clause_id


async def build_bundle(
    session: AsyncSession,
    embedder: Embedder,
    slot: SlotSpec,
    *,
    project_id: uuid.UUID,
    version_ids: Sequence[uuid.UUID],
    reference_date: dt.date,
    labelled: Iterable[Clause] = (),
    mode: SearchMode = "hybrid",
    query: str | None = None,
) -> Bundle:
    """Search hits (or the labelled clauses of a synthetic slot), plus reference context and
    the reviewer's earlier reasons. Empty when nothing was found."""
    bundle = Bundle()
    if labelled:
        bundle.clauses = [_as_bundle_clause(c) for c in list(labelled)[:MAX_LABELLED]]
    elif version_ids:
        filters = ClauseFilter(
            project_id=project_id,
            document_version_ids=list(version_ids),
            reference_date=reference_date,
        )
        hits = await search_clauses(
            session, embedder, query or slot.query, filters, k=SEARCH_K, mode=mode
        )
        for hit in hits:
            detail = await get_clause(session, hit.evidence_id)
            bundle.clauses.append(
                BundleClause(
                    evidence_id=detail.evidence_id,
                    document_version_id=detail.document_version_id,
                    clause_no=detail.clause_no,
                    text=detail.text,
                    text_hash=await _text_hash(session, detail.clause_id),
                )
            )
    if not bundle:
        return bundle
    await _add_reference_context(session, bundle)
    feedback = await rules_memory.prior_feedback(session, project_id, slot.slot_key)
    bundle.prior_feedback = [f"{f.action}: {f.reason}" for f in feedback]
    return bundle


async def _text_hash(session: AsyncSession, clause_id: uuid.UUID) -> str:
    row = await session.get(Clause, clause_id)
    if row is None:
        raise LookupError(f"clause {clause_id} vanished")
    return row.text_hash
