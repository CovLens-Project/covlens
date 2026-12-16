"""0003 (D-32): one run flow. Data written under 0002 survives the upgrade, and it reverses."""

import datetime as dt
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError

from .conftest import downgrade, reset_schema, upgrade


@pytest.fixture
def at_0002(engine: Engine) -> Iterator[Engine]:
    """The schema at revision 0002; restored to head afterwards for the other tests."""
    reset_schema(engine)
    upgrade(engine, "0002")
    try:
        yield engine
    finally:
        reset_schema(engine)
        upgrade(engine)


def _seed_old_rows(engine: Engine) -> dict[str, uuid.UUID]:
    ids = {k: uuid.uuid4() for k in ("user", "project", "run", "approval_run", "approval_long")}
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (id, email, password_hash, role, display_name) "
                "VALUES (:id, 'u@x.test', 'h', 'operator', 'u')"
            ),
            {"id": ids["user"]},
        )
        conn.execute(
            text(
                "INSERT INTO projects (id, code, name, language, config_key) "
                "VALUES (:id, 'VL', 'p', 'en', 'vl')"
            ),
            {"id": ids["project"]},
        )
        conn.execute(
            text(
                "INSERT INTO runs (id, project_id, run_no, mode, apply_mock_defaults, "
                "period_start, period_end, tz, reference_date, status, missing, requested_by) "
                "VALUES (:id, :p, 'VL-1', 'mock', true, :s, :e, 'UTC', :e, 'queued', '{}', :u)"
            ),
            {
                "id": ids["run"],
                "p": ids["project"],
                "u": ids["user"],
                "s": dt.date(2026, 1, 1),
                "e": dt.date(2026, 3, 31),
            },
        )
        for key, scope in (("approval_run", "run"), ("approval_long", "long_term")):
            conn.execute(
                text(
                    "INSERT INTO approvals (id, target_kind, target_id, approved_by, scope, "
                    "run_id, basis_clause_hashes, approved_at) "
                    "VALUES (:id, 'rule', :t, :u, :scope, :r, '{}', now())"
                ),
                {"id": ids[key], "t": uuid.uuid4(), "u": ids["user"], "scope": scope,
                 "r": ids["run"]},
            )  # fmt: skip
        conn.execute(
            text(
                "INSERT INTO findings (run_id, input_set_id, item_key, stage, verdict, "
                "reason_codes, flags, evidence) VALUES (:r, :i, 'k', 1, 'normal', '{}', "
                "'{mock,provisional}', '[]')"
            ),
            {"r": ids["run"], "i": uuid.uuid4()},
        )
    return ids


def test_upgrade_folds_run_scope_and_drops_mock_flag_and_mode(at_0002: Engine) -> None:
    ids = _seed_old_rows(at_0002)
    upgrade(at_0002)
    with at_0002.connect() as conn:
        scopes = dict(conn.execute(text("SELECT id, scope FROM approvals")).all())
        flags = conn.execute(text("SELECT flags FROM findings")).scalar_one()
    assert scopes == {ids["approval_run"]: "long_term", ids["approval_long"]: "long_term"}
    assert flags == ["provisional"]
    columns = {c["name"] for c in inspect(at_0002).get_columns("runs")}
    assert not columns & {"mode", "apply_mock_defaults"}
    assert "uq_runs_active_project_period" in {
        i["name"] for i in inspect(at_0002).get_indexes("runs")
    }


def test_new_constraints_reject_the_removed_values(at_0002: Engine) -> None:
    ids = _seed_old_rows(at_0002)
    upgrade(at_0002)
    with pytest.raises(IntegrityError, match="ck_approvals_scope_valid"), at_0002.begin() as conn:
        conn.execute(text("UPDATE approvals SET scope = 'run' WHERE id = :i"),
                     {"i": ids["approval_run"]})  # fmt: skip
    with pytest.raises(IntegrityError, match="ck_findings_flags_valid"), at_0002.begin() as conn:
        conn.execute(text("UPDATE findings SET flags = '{mock}'"))


def test_downgrade_restores_the_old_shape(at_0002: Engine) -> None:
    upgrade(at_0002)
    downgrade(at_0002, "0002")
    columns = {c["name"] for c in inspect(at_0002).get_columns("runs")}
    assert {"mode", "apply_mock_defaults"} <= columns
    _seed_old_rows(at_0002)  # old-shape inserts work again, including `run` scope and `mock`
