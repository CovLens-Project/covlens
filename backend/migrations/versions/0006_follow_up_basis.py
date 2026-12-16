"""follow-up basis, log and close time

Follow-ups now remember which publication made them, who set them (`source`), whether they
still point at findings (`linked`), the basis frozen at publish time (`snapshot`), the
handling log and when they were closed (05 §2, screens 51-52).

`publication_id` is NOT NULL: nothing wrote follow-up rows before this revision, so the table
is empty and every later row comes from a publication.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-17 13:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SOURCE = "ck_follow_ups_source_valid"
_STATUS = "ck_follow_ups_status_valid"
_FK = "fk_follow_ups_publication_id_publications"
_IX = "ix_follow_ups_publication_id"


def upgrade() -> None:
    op.add_column("follow_ups", sa.Column("publication_id", sa.UUID(), nullable=False))
    op.add_column(
        "follow_ups", sa.Column("source", sa.Text(), server_default="manual", nullable=False)
    )
    op.add_column(
        "follow_ups",
        sa.Column("linked", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column(
        "follow_ups", sa.Column("snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )
    op.add_column(
        "follow_ups",
        sa.Column(
            "log",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column("follow_ups", sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key(op.f(_FK), "follow_ups", "publications", ["publication_id"], ["id"])
    op.create_index(op.f(_IX), "follow_ups", ["publication_id"], unique=False)
    op.create_check_constraint(
        op.f(_SOURCE), "follow_ups", "source IN ('manual', 'cause', 'cause_edited')"
    )
    op.create_check_constraint(op.f(_STATUS), "follow_ups", "status IN ('open', 'done')")


def downgrade() -> None:
    op.drop_constraint(op.f(_STATUS), "follow_ups", type_="check")
    op.drop_constraint(op.f(_SOURCE), "follow_ups", type_="check")
    op.drop_index(op.f(_IX), table_name="follow_ups")
    op.drop_constraint(op.f(_FK), "follow_ups", type_="foreignkey")
    for column in ("closed_at", "log", "snapshot", "linked", "source", "publication_id"):
        op.drop_column("follow_ups", column)
