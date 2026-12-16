"""Seed demo users and the two projects (A-04, OQ-05). Idempotent; safe to run in prod.

Credentials come from the environment only. Existing users keep their password unless
`--reset-passwords` is given.
"""

import argparse
import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from covlens.api.auth import hash_password, normalize_email
from covlens.db.models.accounts import Project, User
from covlens.db.session import make_sync_engine, make_sync_session_factory
from covlens.domain.types import AssetType, Country, Role, Strategy


class SeedError(Exception):
    pass


@dataclass(frozen=True)
class _UserSpec:
    role: Role
    display_name: str
    email_var: str
    password_var: str


@dataclass(frozen=True)
class _ProjectSpec:
    code: str
    name: str
    language: str
    config_key: str
    asset_type: AssetType
    capacity_value: Decimal
    capacity_unit: str
    strategy: Strategy
    country: Country
    timezone: str


_USERS = (
    _UserSpec(Role.OPERATOR, "Demo Operator", "SEED_OPERATOR_EMAIL", "SEED_OPERATOR_PASSWORD"),
    _UserSpec(Role.REVIEWER, "Demo Reviewer", "SEED_REVIEWER_EMAIL", "SEED_REVIEWER_PASSWORD"),
)
# Names and languages are not in the project YAML; they come from its header comments and the
# source documents (VL: English, AT: Spanish). config_key is the YAML file stem (04 §2.1).
_PROJECTS = (
    # Capacity: CASE-2 rated_capacity_mw 1400, CASE-3 asset label "180 MW".
    _ProjectSpec(
        "VL",
        "Viking Link",
        "en",
        "vl",
        AssetType.SUBSEA_INTERCONNECTOR,
        Decimal(1400),
        "MW",
        Strategy.GRID_INFRA,
        Country.GB,
        "Europe/London",
    ),
    _ProjectSpec(
        "AT",
        "AT Solar",
        "es",
        "at",
        AssetType.SOLAR,
        Decimal(180),
        "MW",
        Strategy.RENEWABLES,
        Country.MX,
        "America/Mexico_City",
    ),
)


def _required_env(env: Mapping[str, str]) -> None:
    missing = [
        var
        for spec in _USERS
        for var in (spec.email_var, spec.password_var)
        if not env.get(var, "").strip()
    ]
    if missing:
        raise SeedError(
            "Set these environment variables before seeding (values are never printed): "
            + ", ".join(missing)
        )


def seed(session: Session, env: Mapping[str, str], *, reset_passwords: bool = False) -> list[str]:
    """Create missing users and projects. Returns report lines (emails and codes only)."""
    _required_env(env)
    lines: list[str] = []
    for user_spec in _USERS:
        email = normalize_email(env[user_spec.email_var])
        user = session.scalar(select(User).where(User.email == email))
        if user is None:
            session.add(
                User(
                    email=email,
                    password_hash=hash_password(env[user_spec.password_var]),
                    role=user_spec.role.value,
                    display_name=user_spec.display_name,
                )
            )
            lines.append(f"user created: {email} ({user_spec.role.value})")
        elif reset_passwords:
            user.password_hash = hash_password(env[user_spec.password_var])
            lines.append(f"user password reset: {email} ({user_spec.role.value})")
        else:
            lines.append(f"user already exists: {email} ({user_spec.role.value})")
    for project_spec in _PROJECTS:
        if session.scalar(select(Project).where(Project.code == project_spec.code)) is None:
            session.add(
                Project(
                    code=project_spec.code,
                    name=project_spec.name,
                    language=project_spec.language,
                    config_key=project_spec.config_key,
                    auto_publish=False,
                    asset_type=project_spec.asset_type.value,
                    capacity_value=project_spec.capacity_value,
                    capacity_unit=project_spec.capacity_unit,
                    strategy=project_spec.strategy.value,
                    country=project_spec.country.value,
                    timezone=project_spec.timezone,
                )
            )
            lines.append(f"project created: {project_spec.code}")
        else:
            lines.append(f"project already exists: {project_spec.code}")
    session.commit()
    return lines


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seed demo users and projects.")
    parser.add_argument(
        "--reset-passwords",
        action="store_true",
        help="overwrite the password of users that already exist",
    )
    args = parser.parse_args(argv)
    engine = make_sync_engine()
    try:
        with make_sync_session_factory(engine)() as session:
            lines = seed(session, os.environ, reset_passwords=args.reset_passwords)
    except SeedError as exc:
        print(f"seed failed: {exc}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
