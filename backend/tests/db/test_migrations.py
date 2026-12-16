from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, inspect, text

import covlens.db.models  # noqa: F401
from covlens.db.base import Base

from .conftest import downgrade, reset_schema, upgrade

# 04 §2, written out by hand so a renamed or dropped table is caught.
EXPECTED_TABLES = {
    "users", "projects",
    "uploads", "documents", "document_versions", "clauses", "clause_translations",
    "clause_chunks", "clause_refs", "clause_labels", "model_cells", "cell_mappings",
    "actual_series", "outage_events",
    "runs", "run_inputs", "run_input_exclusions", "run_steps", "jobs", "market_snapshots",
    "rule_versions", "approvals", "coverage_reports", "missing_type_approvals",
    "findings", "calc_records", "explanations", "hypotheses", "questions",
    "interpretation_results",
    "review_requests", "review_decisions", "checklist_items", "report_drafts",
    "watchlist_proposals", "publications", "follow_ups",
    "llm_calls", "audit_events",
}  # fmt: skip


def test_all_design_tables_exist(engine: Engine) -> None:
    present = set(inspect(engine).get_table_names()) - {"alembic_version"}
    assert present == EXPECTED_TABLES


def test_models_match_migration(engine: Engine) -> None:
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == []


def test_extensions_installed(engine: Engine) -> None:
    with engine.connect() as conn:
        names = set(conn.execute(text("SELECT extname FROM pg_extension")).scalars())
    assert {"vector", "pgcrypto"} <= names


def test_every_table_has_id_and_created_at(engine: Engine) -> None:
    insp = inspect(engine)
    for table in EXPECTED_TABLES:
        cols = {c["name"] for c in insp.get_columns(table)}
        assert {"id", "created_at"} <= cols, table


def test_downgrade_then_upgrade_again(engine: Engine) -> None:
    downgrade(engine)
    assert set(inspect(engine).get_table_names()) == {"alembic_version"}
    upgrade(engine)
    assert set(inspect(engine).get_table_names()) - {"alembic_version"} == EXPECTED_TABLES


def test_upgrade_on_empty_database(engine: Engine) -> None:
    reset_schema(engine)
    upgrade(engine)
    assert set(inspect(engine).get_table_names()) - {"alembic_version"} == EXPECTED_TABLES


def test_clause_child_foreign_keys_follow_their_clause(engine: Engine) -> None:
    """I-30: re-splitting a version deletes clauses, so their children must go with them."""
    insp = inspect(engine)
    rules = {
        (table, tuple(fk["constrained_columns"])): fk["options"].get("ondelete")
        for table in ("clause_chunks", "clause_labels", "clause_refs")
        for fk in insp.get_foreign_keys(table)
        if fk["referred_table"] == "clauses"
    }
    assert rules == {
        ("clause_chunks", ("clause_id",)): "CASCADE",
        ("clause_labels", ("clause_id",)): "CASCADE",
        ("clause_refs", ("from_clause_id",)): "CASCADE",
        ("clause_refs", ("to_clause_id",)): "SET NULL",
    }
