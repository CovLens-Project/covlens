"""0008: rule_versions.status accepts `rejected`."""

from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from .conftest import downgrade, reset_schema, upgrade

_SEED = (
    "INSERT INTO users (id, email, password_hash, role, display_name) "
    "VALUES ('00000000-0000-0000-0000-000000000001', 'u@example.test', 'x', 'operator', 'U');"
    "INSERT INTO projects (id, code, name, language, config_key) "
    "VALUES ('00000000-0000-0000-0000-000000000002', 'ZZ', 'p', 'en', 'generic');"
    "INSERT INTO runs (id, project_id, run_no, period_start, period_end, tz, reference_date, "
    "status, missing, requested_by) VALUES ('00000000-0000-0000-0000-000000000003', "
    "'00000000-0000-0000-0000-000000000002', 'ZZ-R1', '2025-04-01', '2026-03-31', 'UTC', "
    "'2025-12-31', 'queued', '{}', '00000000-0000-0000-0000-000000000001')"
)


@pytest.fixture
def at_0007(engine: Engine) -> Iterator[Engine]:
    reset_schema(engine)
    upgrade(engine, "0007")
    try:
        yield engine
    finally:
        reset_schema(engine)
        upgrade(engine)


def _constraint(engine: Engine) -> str:
    with engine.connect() as conn:
        return conn.execute(
            text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = :n"),
            {"n": "ck_rule_versions_status_valid"},
        ).scalar_one()


def _insert_rule(engine: Engine, status: str) -> None:
    cols = (
        "project_id, run_id, input_set_id, slot_key, formula_id, input_refs, metric, "
        "comparator, threshold, period, evidence_ids, basis_clause_hashes, author, status"
    )
    values = (
        "'00000000-0000-0000-0000-000000000002', '00000000-0000-0000-0000-000000000003', "
        "'00000000-0000-0000-0000-000000000009', 's', 'f', '[]', 'm', '>=', '{}', 'p', '{}', "
        "'{}', 'MOCK', :s"
    )
    with engine.begin() as conn:
        sql = f"INSERT INTO rule_versions ({cols}) VALUES ({values})"  # noqa: S608 - constants
        conn.execute(text(sql), {"s": status})


def test_rejected_is_refused_before_and_accepted_after_upgrade(at_0007: Engine) -> None:
    assert "rejected" not in _constraint(at_0007)
    upgrade(at_0007)
    assert "'rejected'" in _constraint(at_0007)


def test_rejected_rule_rows_can_be_stored_and_junk_still_cannot(at_0007: Engine) -> None:
    upgrade(at_0007)
    with at_0007.begin() as conn:
        for statement in _SEED.split(";"):
            conn.execute(text(statement))
    _insert_rule(at_0007, "rejected")
    with pytest.raises(IntegrityError, match="ck_rule_versions_status_valid"):
        _insert_rule(at_0007, "bogus")


def test_downgrade_turns_rejected_rules_into_needs_human_and_drops_the_value(
    at_0007: Engine,
) -> None:
    upgrade(at_0007)
    with at_0007.begin() as conn:
        for statement in _SEED.split(";"):
            conn.execute(text(statement))
    _insert_rule(at_0007, "rejected")
    downgrade(at_0007, "0007")
    assert "rejected" not in _constraint(at_0007)
    with at_0007.connect() as conn:
        statuses = conn.execute(text("SELECT status FROM rule_versions")).scalars().all()
    assert statuses == ["needs_human"]
