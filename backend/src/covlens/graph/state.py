"""Graph state and the resume payload (03 §2.3, §3).

Only IDs and small flags live here: the checkpoint stores this state, and big data
(clauses, finding tables) are DB rows.
"""

import operator
from typing import Annotated, Any, Literal, NotRequired, TypedDict
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class PrepResult(TypedDict):
    status: Literal["ok", "partial", "failed"]
    reason: str | None
    work: int  # newly processed items
    reuse: int  # reused items
    clauses: NotRequired[int]  # clause count behind the branch, for run_steps.summary (05 §2.4)


def merge_prep(left: dict[str, PrepResult], right: dict[str, PrepResult]) -> dict[str, PrepResult]:
    # The three parallel branches each write their own key (03 §2.1); merge per key so
    # one branch never overwrites another's result.
    return {**left, **right}


class RunState(TypedDict):
    run_id: str
    project_id: str
    reference_date: str  # ISO date
    period: dict[str, Any]  # start, end, tz
    input_set_id: str
    missing: list[str]
    prep: Annotated[dict[str, PrepResult], merge_prep]  # "clauses", "model", "actuals"
    rule_version_ids: list[str]
    finding_ids: list[str]
    needs_explain: bool
    explanation_ids: list[str]
    review: dict[str, Any] | None  # request ids, decision ids, route
    draft_id: str | None
    publication_id: str | None
    warnings: Annotated[list[dict[str, Any]], operator.add]


Route = Literal["approve", "revise_rules", "supplement", "reject_run", "publish"]


class ResumePayload(BaseModel):
    """Value handed to `Command(resume=...)`. `route` is decided by the API (03 §2.3)."""

    model_config = ConfigDict(extra="forbid")

    route: Route
    decision_ids: list[UUID]  # review_decisions rows; reasons live in the DB
    reviewer_id: UUID
