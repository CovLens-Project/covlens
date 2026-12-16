from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field

from covlens.api.schemas.common import ApiModel, Evidence
from covlens.domain.types import (
    ChecklistStatus,
    DecisionAction,
    ResumeRoute,
    ReviewRequestKind,
    RunStatus,
)


class ChecklistItem(ApiModel):
    finding_id: UUID
    item_key: str
    title: str
    status: ChecklistStatus
    note: str | None = None
    checked_by: UUID | None = None
    checked_at: datetime | None = None


class ChecklistResponse(ApiModel):
    items: list[ChecklistItem]
    total: int
    all_checked: bool


class ChecklistPutRequest(ApiModel):
    # Both agreed and disagreed need a note (SR-33).
    status: Literal[ChecklistStatus.AGREED, ChecklistStatus.DISAGREED]
    note: str = Field(min_length=1)


class ReviewOption(ApiModel):
    value: str
    label: str
    preview: dict[str, object] | None = None


class ReviewRequestOut(ApiModel):
    id: UUID
    kind: ReviewRequestKind
    target_id: str
    title: str
    why: str
    options: list[ReviewOption]
    impact: dict[str, object] = Field(default_factory=dict)
    evidence: list[Evidence] = Field(default_factory=list)
    status: str


class ReviewResponse(ApiModel):
    locked: bool
    requests: list[ReviewRequestOut]


class DecisionIn(ApiModel):
    request_id: UUID | None = None
    action: DecisionAction
    reason: str = Field(min_length=1)  # empty reason is 422 (05 §2.5)
    payload: dict[str, object] = Field(default_factory=dict)


class DecisionsRequest(ApiModel):
    decisions: list[DecisionIn] = Field(min_length=1)


class DecisionsResponse(ApiModel):
    route: ResumeRoute
    status: RunStatus


class ResumeResponse(ApiModel):
    status: RunStatus
