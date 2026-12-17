"""jobs.kind gains `clause.translate` (F-06)

A failed or check-failed clause translation can be requested again for that one clause.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-17 18:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NAME = "ck_jobs_kind_valid"
_OLD = "kind IN ('run.start', 'run.resume', 'document.ingest')"
_NEW = "kind IN ('run.start', 'run.resume', 'document.ingest', 'clause.translate')"


def _swap(expr: str) -> None:
    op.drop_constraint(op.f(_NAME), "jobs", type_="check")
    op.create_check_constraint(op.f(_NAME), "jobs", expr)


def upgrade() -> None:
    _swap(_NEW)


def downgrade() -> None:
    # The old schema cannot hold the kind; those jobs only repeat an optional display step.
    op.execute("DELETE FROM jobs WHERE kind = 'clause.translate'")
    _swap(_OLD)
