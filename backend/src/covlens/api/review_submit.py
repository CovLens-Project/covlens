"""Write side of the review: validate a decision bundle before the graph sees it (D-39 (6))."""

import uuid
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.api.errors import ApiError
from covlens.api.schemas.review import DecisionIn
from covlens.db.models import ReviewRequest, RuleVersion
from covlens.db.models.review import REQUEST_PENDING
from covlens.domain.types import DecisionAction, ReviewRequestKind
from covlens.graph.review_apply import ALLOWED_DECISIONS
from covlens.graph.review_core import RuleRevision, interpretation_index

INVALID_DECISION = "INVALID_DECISION"
_NEEDS_REQUEST = (DecisionAction.APPROVE, DecisionAction.REVISE, DecisionAction.REJECT)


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


async def validate_decisions(
    db: AsyncSession, run_id: uuid.UUID, input_set_id: uuid.UUID | None, decisions: list[DecisionIn]
) -> list[ReviewRequestKind | None]:
    """Raise 422 `INVALID_DECISION` for the first bad decision; return each one's request kind."""
    ids = {d.request_id for d in decisions if d.request_id is not None}
    requests = {
        r.id: r for r in await db.scalars(select(ReviewRequest).where(ReviewRequest.id.in_(ids)))
    }
    rule_ids = {r.target_id for r in requests.values() if r.target_id is not None}
    rules = {
        r.id: r for r in await db.scalars(select(RuleVersion).where(RuleVersion.id.in_(rule_ids)))
    }
    seen: set[uuid.UUID] = set()
    kinds: list[ReviewRequestKind | None] = []
    for index, decision in enumerate(decisions):
        if not decision.reason.strip():
            raise _invalid(index, "reason_blank")
        request = requests.get(decision.request_id) if decision.request_id else None
        if decision.request_id is not None and (request is None or request.run_id != run_id):
            raise _invalid(index, "request_not_in_run")
        if decision.action in _NEEDS_REQUEST:
            if request is None:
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
        if decision.action in _NEEDS_REQUEST and (decision.action, kind) not in ALLOWED_DECISIONS:
            raise _invalid(index, "action_not_allowed_for_kind")
        rule = rules.get(request.target_id) if request and request.target_id else None
        _check_payload(index, decision, kind, request, rule)
        kinds.append(kind)
    return kinds
