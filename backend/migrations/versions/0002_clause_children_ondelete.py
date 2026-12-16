"""clause child tables follow their clause on delete (I-30)

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-16 12:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (table, column, ondelete after upgrade). A reference whose target clause disappears stays
# and becomes unlinked (to_clause_id NULL), so it can be re-linked or reported as broken.
_FKS = [
    ("clause_chunks", "clause_id", "CASCADE"),
    ("clause_labels", "clause_id", "CASCADE"),
    ("clause_refs", "from_clause_id", "CASCADE"),
    ("clause_refs", "to_clause_id", "SET NULL"),
]


def _recreate(ondelete: str | None, table: str, column: str) -> None:
    name = f"fk_{table}_{column}_clauses"
    op.drop_constraint(name, table, type_="foreignkey")
    op.create_foreign_key(name, table, "clauses", [column], ["id"], ondelete=ondelete)


def upgrade() -> None:
    for table, column, ondelete in _FKS:
        _recreate(ondelete, table, column)


def downgrade() -> None:
    for table, column, _ in _FKS:
        _recreate(None, table, column)
