"""one run flow for every input (D-32)

Drops runs.mode and runs.apply_mock_defaults, the `run` approval scope, the `mock` finding
flag and the `mock_in_public_run` exclusion reason.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-16 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ACTIVE = (
    "status IN ('queued', 'running', 'waiting_review', 'waiting_supplement', 'waiting_publish')"
)
_OLD_FLAGS = "'human_check', 'pending_approval', 'provisional', 'mock', 'unexplained'"
_NEW_FLAGS = "'human_check', 'pending_approval', 'provisional', 'unexplained'"
_OLD_REASONS = "'not_valid_on_reference_date', 'mock_in_public_run', 'superseded'"
_NEW_REASONS = "'not_valid_on_reference_date', 'superseded'"


def _swap_check(table: str, name: str, expr: str) -> None:
    op.drop_constraint(op.f(name), table, type_="check")
    op.create_check_constraint(op.f(name), table, expr)


def upgrade() -> None:
    # Run-scoped approvals become durable: every approved rule goes to long-term memory.
    op.execute("UPDATE approvals SET scope = 'long_term' WHERE scope = 'run'")
    _swap_check("approvals", "ck_approvals_scope_valid", "scope IN ('long_term')")

    op.execute("UPDATE findings SET flags = array_remove(flags, 'mock')")
    _swap_check("findings", "ck_findings_flags_valid", f"flags <@ ARRAY[{_NEW_FLAGS}]::text[]")

    op.execute("DELETE FROM run_input_exclusions WHERE reason = 'mock_in_public_run'")
    _swap_check(
        "run_input_exclusions",
        "ck_run_input_exclusions_reason_valid",
        f"reason IN ({_NEW_REASONS})",
    )

    op.drop_index("uq_runs_active_project_mode_period", table_name="runs")
    op.drop_constraint(op.f("ck_runs_mode_valid"), "runs", type_="check")
    op.drop_column("runs", "mode")
    op.drop_column("runs", "apply_mock_defaults")
    op.create_index(
        "uq_runs_active_project_period",
        "runs",
        ["project_id", "period_start", "period_end"],
        unique=True,
        postgresql_where=sa.text(_ACTIVE),
    )


def downgrade() -> None:
    # Values folded into `long_term` and flags dropped on the way up cannot come back.
    op.drop_index("uq_runs_active_project_period", table_name="runs")
    op.add_column(
        "runs", sa.Column("mode", sa.Text(), server_default=sa.text("'public'"), nullable=False)
    )
    op.alter_column("runs", "mode", server_default=None)
    op.add_column(
        "runs",
        sa.Column(
            "apply_mock_defaults", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
    op.create_check_constraint(op.f("ck_runs_mode_valid"), "runs", "mode IN ('public', 'mock')")
    op.create_index(
        "uq_runs_active_project_mode_period",
        "runs",
        ["project_id", "mode", "period_start", "period_end"],
        unique=True,
        postgresql_where=sa.text(_ACTIVE),
    )

    _swap_check(
        "run_input_exclusions",
        "ck_run_input_exclusions_reason_valid",
        f"reason IN ({_OLD_REASONS})",
    )
    _swap_check("findings", "ck_findings_flags_valid", f"flags <@ ARRAY[{_OLD_FLAGS}]::text[]")
    _swap_check("approvals", "ck_approvals_scope_valid", "scope IN ('long_term', 'run')")
