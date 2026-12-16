"""asset profile and settings on projects

Adds the columns behind the asset list and settings (wireframe v3) and lifts the VL/AT-only
code check so people can register new assets (D-32: one service flow).

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-17 09:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CHECKS = {
    "ck_projects_asset_type_valid": "asset_type IN ('subsea_interconnector', 'solar')",
    "ck_projects_strategy_valid": "strategy IN ('grid_infra', 'renewables')",
    "ck_projects_country_valid": "country IN ('GB', 'MX')",
    "ck_projects_check_cycle_valid": "check_cycle IN ('quarterly', 'semiannual', 'annual')",
    "ck_projects_capacity_both_or_none": "(capacity_value IS NULL) = (capacity_unit IS NULL)",
}
_COLUMNS = (
    "asset_type",
    "capacity_value",
    "capacity_unit",
    "strategy",
    "country",
    "timezone",
    "description",
    "owner",
    "reviewer",
    "check_cycle",
    "archived",
    "updated_at",
)

# Known assets. Capacity: VL rated_capacity_mw 1400 (CASE-2 JSON), AT "180 MW" (CASE-3 JSON).
# Owner and reviewer are not in any repository document, so they stay NULL.
_KNOWN = (
    ("VL", "subsea_interconnector", 1400, "MW", "grid_infra", "GB", "Europe/London"),
    ("AT", "solar", 180, "MW", "renewables", "MX", "America/Mexico_City"),
)


def upgrade() -> None:
    op.add_column("projects", sa.Column("asset_type", sa.Text(), nullable=True))
    op.add_column("projects", sa.Column("capacity_value", sa.Numeric(), nullable=True))
    op.add_column("projects", sa.Column("capacity_unit", sa.Text(), nullable=True))
    op.add_column("projects", sa.Column("strategy", sa.Text(), nullable=True))
    op.add_column("projects", sa.Column("country", sa.Text(), nullable=True))
    op.add_column("projects", sa.Column("timezone", sa.Text(), nullable=True))
    op.add_column("projects", sa.Column("description", sa.Text(), nullable=True))
    op.add_column("projects", sa.Column("owner", sa.Text(), nullable=True))
    op.add_column("projects", sa.Column("reviewer", sa.Text(), nullable=True))
    op.add_column(
        "projects",
        sa.Column("check_cycle", sa.Text(), server_default="quarterly", nullable=False),
    )
    op.add_column(
        "projects",
        sa.Column("archived", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column(
        "projects",
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    for name, expr in _CHECKS.items():
        op.create_check_constraint(op.f(name), "projects", expr)

    for code, asset_type, cap, unit, strategy, country, tz in _KNOWN:
        op.execute(
            sa.text(
                "UPDATE projects SET asset_type = :a, capacity_value = :c, capacity_unit = :u, "
                "strategy = :s, country = :k, timezone = :t WHERE code = :code"
            ).bindparams(a=asset_type, c=cap, u=unit, s=strategy, k=country, t=tz, code=code)
        )

    op.drop_constraint(op.f("ck_projects_code_valid"), "projects", type_="check")


def downgrade() -> None:
    # Fails if an asset with another code exists: those rows must be removed first.
    op.create_check_constraint(op.f("ck_projects_code_valid"), "projects", "code IN ('VL', 'AT')")
    for name in _CHECKS:
        op.drop_constraint(op.f(name), "projects", type_="check")
    for column in reversed(_COLUMNS):
        op.drop_column("projects", column)
