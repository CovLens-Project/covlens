"""0005: runs.reason is nullable and limited to the CheckReason codes."""

from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError

from covlens.domain.types import CheckReason

from .conftest import downgrade, reset_schema, upgrade

_SEED = (
    "INSERT INTO users (id, email, password_hash, role, display_name) "
    "VALUES ('00000000-0000-0000-0000-000000000001', 'u@example.test', 'x', 'operator', 'U');"
    "INSERT INTO projects (id, code, name, language, config_key) "
    "VALUES ('00000000-0000-0000-0000-000000000002', 'ZZ', 'p', 'en', 'generic')"
)
_RUN = (
    "INSERT INTO runs (project_id, run_no, period_start, period_end, tz, reference_date, "
    "status, missing, requested_by{col}) VALUES ('00000000-0000-0000-0000-000000000002', "
    "'ZZ-R1', '2025-04-01', '2026-03-31', 'UTC', '2025-12-31', 'queued', '{{}}', "
    "'00000000-0000-0000-0000-000000000001'{val})"
)


@pytest.fixture
def at_0004(engine: Engine) -> Iterator[Engine]:
    reset_schema(engine)
    upgrade(engine, "0004")
    try:
        yield engine
    finally:
        reset_schema(engine)
        upgrade(engine)


def _insert(engine: Engine, reason: str | None) -> None:
    sql = (
        _RUN.format(col=", reason", val=f", '{reason}'") if reason else _RUN.format(col="", val="")
    )
    with engine.begin() as conn:
        conn.execute(text(sql))


def test_upgrade_keeps_existing_runs_with_a_null_reason(at_0004: Engine) -> None:
    with at_0004.begin() as conn:
        for statement in _SEED.split(";"):
            conn.execute(text(statement))
    _insert_before = _RUN.format(col="", val="")
    with at_0004.begin() as conn:
        conn.execute(text(_insert_before))
    upgrade(at_0004)
    with at_0004.connect() as conn:
        assert conn.execute(text("SELECT reason FROM runs")).scalars().all() == [None]


def test_reason_is_limited_to_check_reason_codes(at_0004: Engine) -> None:
    upgrade(at_0004)
    with at_0004.begin() as conn:
        for statement in _SEED.split(";"):
            conn.execute(text(statement))
    _insert(at_0004, None)
    with pytest.raises(IntegrityError, match="ck_runs_reason_valid"):
        _insert(at_0004, "because")
    with at_0004.begin() as conn:
        conn.execute(text("DELETE FROM runs"))
    for reason in CheckReason:
        # One active run per project and period (SR-02): clear the previous row first.
        with at_0004.begin() as conn:
            conn.execute(text("DELETE FROM runs"))
        _insert(at_0004, reason.value)


def test_downgrade_drops_the_column_and_upgrade_restores_it(at_0004: Engine) -> None:
    upgrade(at_0004)
    downgrade(at_0004, "0004")
    assert "reason" not in {c["name"] for c in inspect(at_0004).get_columns("runs")}
    upgrade(at_0004)
    assert "reason" in {c["name"] for c in inspect(at_0004).get_columns("runs")}
