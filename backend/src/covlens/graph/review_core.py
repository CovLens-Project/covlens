"""Pure rules of the review stop (03 §2.2, §2.3): who needs review, which way a decision goes.

No DB and no clock here, so the gate, the API (F-04) and the tests share one answer.
"""

import uuid
from collections.abc import Iterable
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from covlens.domain.types import DecisionAction, ResumeRoute, ReviewRequestKind


class ReviewReason(StrEnum):
    """Which of the four conditions of 03 §2.2 hit; the screen turns codes into Korean."""

    PENDING_APPROVAL = "pending_approval"
    NON_NORMAL_VERDICT = "non_normal_verdict"
    HUMAN_CHECK = "human_check"
    AUTO_PUBLISH_OFF = "auto_publish_off"


class ReviewFacts(BaseModel):
    model_config = ConfigDict(frozen=True)

    unapproved_rules: int = Field(ge=0)  # new rules this run used, not in long-term memory
    proposed_mappings: int = Field(ge=0)
    pending_missing_types: int = Field(default=0, ge=0)  # always-extract types nobody confirmed
    non_normal_findings: int = Field(ge=0)
    human_check_findings: int = Field(ge=0)
    auto_publish: bool


def needs_review(facts: ReviewFacts) -> tuple[bool, list[ReviewReason]]:
    """Any one condition means review (SR-23). A first check has no pre-approved rule, so it
    always hits the first one."""
    reasons = [
        reason
        for hit, reason in (
            (
                facts.unapproved_rules > 0
                or facts.proposed_mappings > 0
                or facts.pending_missing_types > 0,
                ReviewReason.PENDING_APPROVAL,
            ),
            (facts.non_normal_findings > 0, ReviewReason.NON_NORMAL_VERDICT),
            (facts.human_check_findings > 0, ReviewReason.HUMAN_CHECK),
            (not facts.auto_publish, ReviewReason.AUTO_PUBLISH_OFF),
        )
        if hit
    ]
    return bool(reasons), reasons


def route_for(decisions: Iterable[tuple[DecisionAction, ReviewRequestKind | None]]) -> ResumeRoute:
    """Priority `reject_run` > `supplement` > `revise_rules` > `approve` (03 §2.3).

    Approving a reading changes the rule, so it recalculates (`revise_rules`); choosing a
    version re-fixes the inputs (`supplement`). Rejecting a rule, a reading or a mapping
    recalculates too: the items that used it become undeterminable (D-43 (1), 07 D-07). Without
    the recalculation the verdict keeps the reason from before the rejection (I-48 follow-up).
    """
    routes: set[ResumeRoute] = set()
    for action, kind in decisions:
        if action == DecisionAction.REJECT_RUN:
            routes.add(ResumeRoute.REJECT_RUN)
        elif action == DecisionAction.SUPPLEMENT or (
            action == DecisionAction.APPROVE and kind == ReviewRequestKind.VERSION_CONFLICT
        ):
            routes.add(ResumeRoute.SUPPLEMENT)
        elif (
            action == DecisionAction.REVISE
            or (action == DecisionAction.APPROVE and kind == ReviewRequestKind.INTERPRETATION)
            or (
                action == DecisionAction.REJECT
                and kind
                in (
                    ReviewRequestKind.RULE,
                    ReviewRequestKind.INTERPRETATION,
                    ReviewRequestKind.MAPPING,
                )
            )
        ):
            routes.add(ResumeRoute.REVISE_RULES)
    for route in (ResumeRoute.REJECT_RUN, ResumeRoute.SUPPLEMENT, ResumeRoute.REVISE_RULES):
        if route in routes:
            return route
    return ResumeRoute.APPROVE


class RuleRevision(BaseModel):
    """Fields a reviewer may change when revising a rule (05 §2.5 `revise` payload)."""

    model_config = ConfigDict(extra="forbid")

    metric: str | None = None
    comparator: str | None = None
    threshold: dict[str, Any] | None = None
    period: str | None = None
    deductions: list[dict[str, Any]] | None = None
    consequence: str | None = None
    formula_id: str | None = None
    input_refs: list[str] | None = None

    def changes(self) -> dict[str, Any]:
        return self.model_dump(exclude_none=True)


def interpretation_index(choice: str, count: int) -> int:
    """`"A"`, `"B"`, ... or the option value `"0"`, `"1"` (resolve_rules writes indexes)."""
    text = choice.strip()
    index = ord(text.upper()) - ord("A") if len(text) == 1 and text.isalpha() else -1
    if index < 0 and text.isdigit():
        index = int(text)
    if not 0 <= index < count:
        raise ValueError(f"interpretation {choice!r} is not one of the {count} readings")
    return index


def reviewer_actor(reviewer_id: uuid.UUID) -> str:
    return f"user:{reviewer_id}"
