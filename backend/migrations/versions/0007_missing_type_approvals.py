"""missing-type approvals (long-term memory of "no such clause in these documents")

A reviewer can confirm that the contract and licence versions of a run hold no clause of an
always-extracted type (D-43 (4)). The confirmation is keyed by project, clause type and the
hash of the version set, so the same versions are not asked again. `approvals` cannot hold
it: its target is a single row id and its kinds are rule and mapping.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-17 15:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "missing_type_approvals"


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("clause_type", sa.Text(), nullable=False),
        sa.Column("document_set_hash", sa.Text(), nullable=False),
        sa.Column("approved_by", sa.UUID(), nullable=False),
        sa.Column("run_id", sa.UUID(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_reason", sa.Text(), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["approved_by"], ["users.id"], name=op.f("fk_missing_type_approvals_approved_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_missing_type_approvals_project_id_projects"),
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.id"], name=op.f("fk_missing_type_approvals_run_id_runs")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_missing_type_approvals")),
    )
    op.create_index(
        op.f("ix_missing_type_approvals_project_id"), _TABLE, ["project_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_missing_type_approvals_project_id"), table_name=_TABLE)
    op.drop_table(_TABLE)
