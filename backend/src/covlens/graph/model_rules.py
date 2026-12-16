"""Model assumption rules, made by code from the model cell mappings (D-43 (2), 03 §4.5).

The model side of the three-way comparison is not a clause of a contract, so no LLM reads it.
The rule's reference value is the mapped model cell and its evidence is that cell. Its status
follows the mapping, and approving the mapping is the approval of the rule: no review request
is made for the rule itself (`review_store.unapproved_rules` skips rules with `AUTHOR_PREFIX`).
A rejected mapping gives no rule, and a changed mapping gives a new rule version.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.db.models import CellMapping, ModelCell, ReviewRequest, RuleVersion
from covlens.db.models.review import REQUEST_REJECTED
from covlens.domain.config import ProjectConfig
from covlens.domain.types import ReviewRequestKind, RuleStatus
from covlens.graph.prep_inputs import MODEL_ROLE, run_input_versions
from covlens.ingest.model import UNIT_DATE
from covlens.tools.model_cell import choose_mapping

AUTHOR_PREFIX = "mapping:"
COMPARATOR = "=="
SLOT_SUFFIX = "_model_assumption"
_STATUS_OF_MAPPING = {
    "approved": RuleStatus.REUSED,
    "run_approved": RuleStatus.RUN_APPROVED,
    "proposed": RuleStatus.PENDING_APPROVAL,
}


@dataclass(frozen=True)
class ModelRuleSpec:
    """What the rule says. Two passes with equal specs need no new rule version."""

    slot_key: str
    metric: str
    formula_id: str
    value: str | None
    unit: str
    evidence_id: str
    status: RuleStatus
    mapping_id: uuid.UUID

    @property
    def author(self) -> str:
        return f"{AUTHOR_PREFIX}{self.mapping_id}"


def slot_key_for(metric: str) -> str:
    return f"{metric}{SLOT_SUFFIX}"


def _value(cell: ModelCell) -> str | None:
    if cell.unit == UNIT_DATE and cell.value_text:
        return cell.value_text
    if cell.value_num is not None:
        return str(cell.value_num)
    return None


async def _pick_mapping(
    session: AsyncSession, project_id: uuid.UUID, metric: str, version_id: uuid.UUID
) -> tuple[CellMapping, ModelCell] | None:
    """The newest approved mapping of the metric on the run's model file, else the newest
    proposed one. A mapping a person rejected is not used."""
    rows = (
        await session.execute(
            select(CellMapping, ModelCell)
            .join(ModelCell, ModelCell.id == CellMapping.model_cell_id)
            .where(
                CellMapping.project_id == project_id,
                CellMapping.metric == metric,
                ModelCell.document_version_id == version_id,
            )
            .order_by(CellMapping.created_at.desc(), CellMapping.id)
        )
    ).all()
    if not rows:
        return None
    rejected = set(
        await session.scalars(
            select(ReviewRequest.target_id).where(
                ReviewRequest.kind == ReviewRequestKind.MAPPING.value,
                ReviewRequest.status == REQUEST_REJECTED,
                ReviewRequest.target_id.in_([m.id for m, _ in rows]),
            )
        )
    )
    return choose_mapping([(m, c) for m, c in rows], rejected)


async def model_rule_specs(
    session: AsyncSession,
    config: ProjectConfig,
    *,
    project_id: uuid.UUID,
    run_id: uuid.UUID,
    input_set_id: uuid.UUID,
) -> list[ModelRuleSpec]:
    """One spec per metric the project configures that has a usable mapping on this run's model."""
    if not config.model_assumption_metrics:
        return []
    versions = await run_input_versions(session, run_id, input_set_id, {MODEL_ROLE})
    if not versions:
        return []
    _, model_version = versions[0]
    formula_id = config.formulas["model_deviation"]  # config validation guarantees the key
    specs: list[ModelRuleSpec] = []
    for metric in config.model_assumption_metrics:
        picked = await _pick_mapping(session, project_id, metric, model_version.id)
        if picked is None:
            continue
        mapping, cell = picked
        specs.append(
            ModelRuleSpec(
                slot_key=slot_key_for(metric),
                metric=metric,
                formula_id=formula_id,
                value=_value(cell),
                unit=cell.unit or "",
                evidence_id=f"cell:{model_version.id}:{cell.sheet}!{cell.cell}",
                status=_STATUS_OF_MAPPING[mapping.status],
                mapping_id=mapping.id,
            )
        )
    return specs


def same_rule(row: RuleVersion, spec: ModelRuleSpec) -> bool:
    threshold = row.threshold if isinstance(row.threshold, dict) else {}
    return (
        row.status == spec.status.value
        and row.author == spec.author
        and threshold.get("value") == spec.value
        and list(row.evidence_ids) == [spec.evidence_id]
    )


def new_rule(
    spec: ModelRuleSpec,
    *,
    project_id: uuid.UUID,
    run_id: uuid.UUID,
    input_set_id: uuid.UUID,
    supersedes: RuleVersion | None,
) -> RuleVersion:
    return RuleVersion(
        project_id=project_id,
        slot_key=spec.slot_key,
        run_id=run_id,
        input_set_id=input_set_id,
        metric=spec.metric,
        comparator=COMPARATOR,
        threshold={"value": spec.value, "unit": spec.unit},
        period=None,
        deductions=[],
        consequence=None,
        formula_id=spec.formula_id,
        input_refs=[],
        evidence_ids=[spec.evidence_id],
        # A cell has no clause text to hash; the mapping is what approval and change follow.
        basis_clause_hashes=[],
        quote=None,
        status=spec.status.value,
        interpretations=None,
        author=spec.author,
        supersedes_id=supersedes.id if supersedes is not None else None,
    )
