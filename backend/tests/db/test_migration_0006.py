"""0006: follow-ups gain publication, source, snapshot, log and close time."""

from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError

from .conftest import downgrade, reset_schema, upgrade

_NEW = {"publication_id", "source", "linked", "snapshot", "log", "closed_at"}
_SEED = (
    "INSERT INTO users (id, email, password_hash, role, display_name) "
    "VALUES ('00000000-0000-0000-0000-000000000001', 'u@example.test', 'x', 'operator', 'U');"
    "INSERT INTO projects (id, code, name, language, config_key) "
    "VALUES ('00000000-0000-0000-0000-000000000002', 'ZZ', 'p', 'en', 'generic');"
    "INSERT INTO runs (id, project_id, run_no, period_start, period_end, tz, reference_date, "
    "status, missing, requested_by) VALUES ('00000000-0000-0000-0000-000000000003', "
    "'00000000-0000-0000-0000-000000000002', 'ZZ-R1', '2025-04-01', '2026-03-31', 'UTC', "
    "'2025-12-31', 'queued', '{}', '00000000-0000-0000-0000-000000000001');"
    "INSERT INTO report_drafts (id, run_id, input_set_id, version, sections) VALUES "
    "('00000000-0000-0000-0000-000000000004', '00000000-0000-0000-0000-000000000003', "
    "'00000000-0000-0000-0000-000000000009', 1, '[]');"
    "INSERT INTO publications (id, run_id, version, report_draft_id, published_by, s3_key, "
    "published_at) VALUES ('00000000-0000-0000-0000-000000000005', "
    "'00000000-0000-0000-0000-000000000003', 1, '00000000-0000-0000-0000-000000000004', "
    "'MOCK', 'k', now())"
)
_FU = (
    "INSERT INTO follow_ups (run_id, publication_id, title, status{col}) VALUES "
    "('00000000-0000-0000-0000-000000000003', '00000000-0000-0000-0000-000000000005', "
    "'t', {status}{val})"
)


@pytest.fixture
def at_0005(engine: Engine) -> Iterator[Engine]:
    reset_schema(engine)
    upgrade(engine, "0005")
    try:
        yield engine
    finally:
        reset_schema(engine)
        upgrade(engine)


def _seed(engine: Engine) -> None:
    with engine.begin() as conn:
        for statement in _SEED.split(";"):
            conn.execute(text(statement))


def _insert(engine: Engine, status: str = "'open'", col: str = "", val: str = "") -> None:
    with engine.begin() as conn:
        conn.execute(text(_FU.format(col=col, status=status, val=val)))


def test_new_rows_default_to_manual_unlinked_with_an_empty_log(at_0005: Engine) -> None:
    upgrade(at_0005)
    _seed(at_0005)
    _insert(at_0005)
    with at_0005.connect() as conn:
        row = conn.execute(text("SELECT source, linked, log, snapshot, closed_at FROM follow_ups"))
        assert row.one() == ("manual", False, [], None, None)


def test_source_and_status_are_limited_to_known_codes(at_0005: Engine) -> None:
    upgrade(at_0005)
    _seed(at_0005)
    with pytest.raises(IntegrityError, match="ck_follow_ups_status_valid"):
        _insert(at_0005, status="'closed'")
    with pytest.raises(IntegrityError, match="ck_follow_ups_source_valid"):
        _insert(at_0005, col=", source", val=", 'bot'")


def test_downgrade_drops_the_columns_and_upgrade_restores_them(at_0005: Engine) -> None:
    upgrade(at_0005)
    assert {c["name"] for c in inspect(at_0005).get_columns("follow_ups")} >= _NEW
    downgrade(at_0005, "0005")
    assert not _NEW & {c["name"] for c in inspect(at_0005).get_columns("follow_ups")}
    upgrade(at_0005)
    assert {c["name"] for c in inspect(at_0005).get_columns("follow_ups")} >= _NEW
