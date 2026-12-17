"""Write side of the review: validate a decision bundle before the graph sees it (D-39 (6))."""

import uuid
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.api.errors import ApiError
from covlens.api.schemas.review import DecisionIn
from covlens.db.models import CellMapping, Document, ReviewRequest, RuleVersion, Run
from covlens.db.models.review import REQUEST_PENDING
from covlens.domain.types import DecisionAction, ReviewRequestKind
from covlens.graph.review_apply import ALLOWED_DECISIONS
from covlens.graph.review_core import RuleRevision, interpretation_index

INVALID_DECISION = "INVALID_DECISION"
_ON_REQUEST = (DecisionAction.APPROVE, DecisionAction.REVISE, DecisionAction.REJECT)


def _is_run_confirmation(decision: DecisionIn) -> bool:
    """`approve` without a request confirms the verdicts and moves on (05 §2.5, F-04)."""
    return decision.action == DecisionAction.APPROVE and decision.request_id is None


async def _check_run_confirmation(
    db: AsyncSession, run_id: uuid.UUID, input_set_id: uuid.UUID | None, decisions: list[DecisionIn]
) -> None:
    # Alone: next to request decisions it would add nothing, and a revise sends the run back anyway.
    if len(decisions) > 1:
        raise _invalid(
            next(i for i, d in enumerate(decisions) if _is_run_confirmation(d)),
            "run_confirmation_not_alone",
        )
    pending = await db.scalar(
        select(func.count())
        .select_from(ReviewRequest)
        .where(
            ReviewRequest.run_id == run_id,
            ReviewRequest.input_set_id == input_set_id,
            ReviewRequest.status == REQUEST_PENDING,
        )
    )
    if pending:
        raise _invalid(0, "pending_requests_remain")


def _invalid(index: int, reason: str) -> ApiError:
    return ApiError(
        422,
        INVALID_DECISION,
        "A decision cannot be applied",
        {"index": index, "reason": reason},
    )


def _check_payload(
    index: int,
    decision: DecisionIn,
    kind: ReviewRequestKind | None,
    request: ReviewRequest | None,
    rule: RuleVersion | None,
) -> None:
    payload: dict[str, Any] = decision.payload
    if decision.action == DecisionAction.REVISE:
        try:
            changes = RuleRevision.model_validate(payload).changes()
        except ValidationError as exc:
            raise _invalid(index, "revise_payload_invalid") from exc
        if not changes:
            raise _invalid(index, "revise_payload_empty")
    elif decision.action == DecisionAction.APPROVE and kind == ReviewRequestKind.INTERPRETATION:
        choice = payload.get("interpretation")
        count = len((rule.interpretations if rule else None) or [])
        if choice is None:
            raise _invalid(index, "interpretation_missing")
        try:
            interpretation_index(str(choice), count)
        except ValueError:
            raise _invalid(index, "interpretation_out_of_range") from None
    elif decision.action == DecisionAction.APPROVE and kind == ReviewRequestKind.VERSION_CONFLICT:
        offered = {str(o["value"]) for o in (request.options if request else None) or []}
        if str(payload.get("document_version_id")) not in offered:
            raise _invalid(index, "document_version_not_offered")
    elif decision.action == DecisionAction.SUPPLEMENT:
        # An empty list is allowed: the reason says what is missing (05 §2.5 gives no minimum).
        items = payload.get("requested_items", [])
        if not isinstance(items, list) or not all(isinstance(i, str) for i in items):
            raise _invalid(index, "requested_items_invalid")


async def _existing_targets(
    db: AsyncSession, run_id: uuid.UUID, requests: dict[uuid.UUID, ReviewRequest]
) -> dict[ReviewRequestKind, set[uuid.UUID]]:
    """Ids of the request targets that exist in the run's project, by request kind (05 §2.5)."""
    project_id = await db.scalar(select(Run.project_id).where(Run.id == run_id))
    by_kind: dict[str, set[uuid.UUID]] = {}
    for r in requests.values():
        if r.target_id is not None:
            by_kind.setdefault(r.kind, set()).add(r.target_id)

    async def found(model: Any, ids: set[uuid.UUID]) -> set[uuid.UUID]:
        if not ids:
            return set()
        rows = await db.scalars(
            select(model.id).where(model.id.in_(ids), model.project_id == project_id)
        )
        return set(rows)

    rule_ids = by_kind.get(ReviewRequestKind.RULE.value, set()) | by_kind.get(
        ReviewRequestKind.INTERPRETATION.value, set()
    )
    rules = await found(RuleVersion, rule_ids)
    return {
        ReviewRequestKind.RULE: rules,
        ReviewRequestKind.INTERPRETATION: rules,
        ReviewRequestKind.MAPPING: await found(
            CellMapping, by_kind.get(ReviewRequestKind.MAPPING.value, set())
        ),
        ReviewRequestKind.VERSION_CONFLICT: await found(
            Document, by_kind.get(ReviewRequestKind.VERSION_CONFLICT.value, set())
        ),
    }


async def validate_decisions(
    db: AsyncSession, run_id: uuid.UUID, input_set_id: uuid.UUID | None, decisions: list[DecisionIn]
) -> list[ReviewRequestKind | None]:
    """Raise 422 `INVALID_DECISION` for the first bad decision; return each one's request kind."""
    if any(_is_run_confirmation(d) for d in decisions):
        for index, d in enumerate(decisions):
            if not d.reason.strip():
                raise _invalid(index, "reason_blank")
        await _check_run_confirmation(db, run_id, input_set_id, decisions)
        return [None] * len(decisions)
    ids = {d.request_id for d in decisions if d.request_id is not None}
    requests = {
        r.id: r for r in await db.scalars(select(ReviewRequest).where(ReviewRequest.id.in_(ids)))
    }
    rule_ids = {r.target_id for r in requests.values() if r.target_id is not None}
    rules = {
        r.id: r for r in await db.scalars(select(RuleVersion).where(RuleVersion.id.in_(rule_ids)))
    }
    existing = await _existing_targets(db, run_id, requests)
    seen: set[uuid.UUID] = set()
    kinds: list[ReviewRequestKind | None] = []
    for index, decision in enumerate(decisions):
        if not decision.reason.strip():
            raise _invalid(index, "reason_blank")
        request = requests.get(decision.request_id) if decision.request_id else None
        if decision.request_id is not None and (request is None or request.run_id != run_id):
            raise _invalid(index, "request_not_in_run")
        if decision.action in _ON_REQUEST:
            if request is None:  # a request-less approve took the early return above
                raise _invalid(index, "request_required")
            if request.input_set_id != input_set_id:
                raise _invalid(index, "request_not_in_current_round")
            if request.status != REQUEST_PENDING:
                raise _invalid(index, "request_already_decided")
        if request is not None:
            if request.id in seen:
                raise _invalid(index, "request_decided_twice")
            seen.add(request.id)
        kind = ReviewRequestKind(request.kind) if request is not None else None
        if decision.action in _ON_REQUEST and (decision.action, kind) not in ALLOWED_DECISIONS:
            raise _invalid(index, "action_not_allowed_for_kind")
        # No entry for missing_type: it has no target row.
        targets = existing.get(kind) if kind is not None else None
        if request is not None and targets is not None and request.target_id not in targets:
            raise _invalid(index, "target_not_found")
        rule = rules.get(request.target_id) if request and request.target_id else None
        _check_payload(index, decision, kind, request, rule)
        kinds.append(kind)
    return kinds
