"""0009: jobs.kind accepts `clause.translate`; downgrade drops those jobs."""

from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from .conftest import downgrade, reset_schema, upgrade


@pytest.fixture
def at_0008(engine: Engine) -> Iterator[Engine]:
    reset_schema(engine)
    upgrade(engine, "0008")
    try:
        yield engine
    finally:
        reset_schema(engine)
        upgrade(engine)


def _constraint(engine: Engine) -> str:
    with engine.connect() as conn:
        return conn.execute(
            text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = :n"),
            {"n": "ck_jobs_kind_valid"},
        ).scalar_one()


def _insert_job(engine: Engine, kind: str) -> None:
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO jobs (kind, payload) VALUES (:k, CAST('{}' AS jsonb))"), {"k": kind}
        )


def _kinds(engine: Engine) -> list[str]:
    with engine.connect() as conn:
        return list(conn.execute(text("SELECT kind FROM jobs ORDER BY kind")).scalars())


def test_clause_translate_is_refused_before_and_accepted_after_upgrade(at_0008: Engine) -> None:
    assert "clause.translate" not in _constraint(at_0008)
    with pytest.raises(IntegrityError, match="ck_jobs_kind_valid"):
        _insert_job(at_0008, "clause.translate")
    upgrade(at_0008, "0009")
    _insert_job(at_0008, "clause.translate")
    with pytest.raises(IntegrityError, match="ck_jobs_kind_valid"):
        _insert_job(at_0008, "bogus")


def test_downgrade_drops_translate_jobs_and_keeps_the_rest(at_0008: Engine) -> None:
    upgrade(at_0008, "0009")
    _insert_job(at_0008, "clause.translate")
    _insert_job(at_0008, "document.ingest")
    downgrade(at_0008, "0008")
    assert "clause.translate" not in _constraint(at_0008)
    assert _kinds(at_0008) == ["document.ingest"]
    upgrade(at_0008, "0009")
    assert "clause.translate" in _constraint(at_0008)
