"""04 §2.5 findings, calculations, explanations."""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import CheckConstraint
from sqlalchemy.orm import Mapped

from covlens.db.base import (
    Base,
    IdMixin,
    array_in_check,
    fk,
    flag,
    in_check,
    jsonb,
    text_array,
    values_of,
)
from covlens.domain.types import Flag, Verdict

HYPOTHESIS_OUTCOMES = ("supported", "refuted", "no_evidence", "uncertain")
INTERPRETATION_LABELS = ("A", "B")


class Finding(IdMixin, Base):
    __tablename__ = "findings"
    __table_args__ = (
        in_check("verdict", values_of(Verdict)),
        CheckConstraint("stage BETWEEN 1 AND 3", name="stage_valid"),
        array_in_check("flags", values_of(Flag)),
    )

    run_id: Mapped[uuid.UUID] = fk("runs", index=True)
    input_set_id: Mapped[uuid.UUID]
    rule_version_id: Mapped[uuid.UUID | None] = fk("rule_versions", nullable=True)
    item_key: Mapped[str]
    stage: Mapped[int]
    verdict: Mapped[str]
    reason_codes: Mapped[list[str]] = text_array()
    flags: Mapped[list[str]] = text_array()
    consistency: Mapped[Any | None] = jsonb(nullable=True)
    compliance: Mapped[Any | None] = jsonb(nullable=True)
    deviation: Mapped[Any | None] = jsonb(nullable=True)
    evidence: Mapped[Any] = jsonb()
    alert_policy_version: Mapped[str | None]
    next_test_date: Mapped[dt.date | None]
    overridden_by_review: Mapped[bool] = flag()


class CalcRecord(IdMixin, Base):
    __tablename__ = "calc_records"

    finding_id: Mapped[uuid.UUID] = fk("findings", index=True)
    formula_id: Mapped[str]
    formula_version: Mapped[str]
    inputs: Mapped[Any] = jsonb()
    intermediates: Mapped[Any] = jsonb()
    result: Mapped[Any] = jsonb()


class Explanation(IdMixin, Base):
    __tablename__ = "explanations"

    finding_id: Mapped[uuid.UUID] = fk("findings", index=True)
    factors: Mapped[Any] = jsonb()
    residual_ratio: Mapped[Decimal | None]
    unexplained: Mapped[bool] = flag()
    forecast: Mapped[Any | None] = jsonb(nullable=True)


class Hypothesis(IdMixin, Base):
    __tablename__ = "hypotheses"
    __table_args__ = (in_check("outcome", HYPOTHESIS_OUTCOMES),)

    explanation_id: Mapped[uuid.UUID] = fk("explanations", index=True)
    text: Mapped[str]
    check: Mapped[Any] = jsonb()
    outcome: Mapped[str]
    evidence: Mapped[Any | None] = jsonb(nullable=True)


class Question(IdMixin, Base):
    __tablename__ = "questions"

    explanation_id: Mapped[uuid.UUID] = fk("explanations", index=True)
    to_role: Mapped[str]
    text: Mapped[str]
    reason: Mapped[str]


class InterpretationResult(IdMixin, Base):
    __tablename__ = "interpretation_results"
    __table_args__ = (
        in_check("label", INTERPRETATION_LABELS),
        in_check("verdict", values_of(Verdict)),
    )

    finding_id: Mapped[uuid.UUID] = fk("findings", index=True)
    label: Mapped[str]
    description: Mapped[str]
    calc_record_id: Mapped[uuid.UUID | None] = fk("calc_records", nullable=True)
    verdict: Mapped[str]
