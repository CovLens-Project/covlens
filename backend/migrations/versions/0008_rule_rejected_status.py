"""rule_versions.status gains `rejected` (D-39 (3))

A rejected rule used to be recorded only as a rejected review request. The rule row now
carries the state too, so the rule list and later passes can tell it apart.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-17 16:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NAME = "ck_rule_versions_status_valid"
_OLD = "status IN ('reused', 'pending_approval', 'needs_human', 'run_approved', 'human_revised')"
_NEW = (
    "status IN ('reused', 'pending_approval', 'needs_human', 'run_approved', 'human_revised', "
    "'rejected')"
)


def _swap(expr: str) -> None:
    op.drop_constraint(op.f(_NAME), "rule_versions", type_="check")
    op.create_check_constraint(op.f(_NAME), "rule_versions", expr)


def upgrade() -> None:
    _swap(_NEW)


def downgrade() -> None:
    # The old schema cannot say "rejected"; the rejected review request still records it.
    op.execute("UPDATE rule_versions SET status = 'needs_human' WHERE status = 'rejected'")
    _swap(_OLD)
