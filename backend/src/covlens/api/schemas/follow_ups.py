from datetime import date, datetime
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from covlens.api.schemas.common import ApiModel, Evidence, ProjectRef
from covlens.api.schemas.findings import Hypothesis
from covlens.domain.types import FollowUpSource, FollowUpStatus, Verdict


class FollowUpRow(ApiModel):
    id: UUID
    project: ProjectRef
    run_id: UUID
    run_no: str
    period_label: str
    report_version: int
    title: str
    owner: str | None = None
    due_date: date | None = None
    status: FollowUpStatus
    # Open and past its due date; the server decides so every screen agrees on "today".
    overdue: bool = False
    closed_at: datetime | None = None


class FollowUpFinding(ApiModel):
    # The item key the snapshot stored ("cod_obligation:contract_cod:at.cod_delay_days").
    title: str
    # Readable name of the finding (metric display name), looked up from the finding row.
    display_title: str | None = None
    verdict: Verdict
    note: str | None = None


class FollowUpLogEntry(ApiModel):
    at: datetime
    actor: str  # user display name or "agent"
    text: str


# Snapshot taken at publish time so the basis does not move when later runs change (screen 52).
class FollowUpDetail(FollowUpRow):
    publication_id: UUID | None = None
    published_at: datetime | None = None
    source: FollowUpSource
    # False once the reviewer rewrote a cause proposal and it no longer points at findings.
    linked: bool = False
    findings: list[FollowUpFinding] = Field(default_factory=list)
    cause_status: str | None = None
    cause_note: str | None = None
    hypotheses: list[Hypothesis] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    review_comment: str | None = None
    log: list[FollowUpLogEntry] = Field(default_factory=list)


class FollowUpPatch(ApiModel):
    owner: str | None = None
    due_date: date | None = None
    note: str | None = None
    status: FollowUpStatus | None = None

    @field_validator("note")
    @classmethod
    def _note_not_blank(cls, value: str | None) -> str | None:
        # A note of spaces records nothing; strip before the emptiness check (screen 52).
        if value is not None and not value.strip():
            raise ValueError("note must not be blank")
        return value.strip() if value is not None else None

    @model_validator(mode="after")
    def _closing_needs_note(self) -> "FollowUpPatch":
        # Closing records one line of outcome (screen 52 "끝냄").
        if self.status is FollowUpStatus.DONE and not self.note:
            raise ValueError("closing a follow-up needs a note")
        return self
