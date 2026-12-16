"""why a run was started

`runs.reason` holds the CheckReason the operator picked at intake. The intake API that
writes it comes later, so existing and new rows stay NULL until then.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-17 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CHECK = "ck_runs_reason_valid"
_VALUES = "'quarter_close', 'new_diligence', 'document_revision', 'model_change', 'correction'"


def upgrade() -> None:
    op.add_column("runs", sa.Column("reason", sa.Text(), nullable=True))
    op.create_check_constraint(op.f(_CHECK), "runs", f"reason IN ({_VALUES})")


def downgrade() -> None:
    op.drop_constraint(op.f(_CHECK), "runs", type_="check")
    op.drop_column("runs", "reason")
