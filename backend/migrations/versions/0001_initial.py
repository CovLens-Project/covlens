"""initial schema (04 data model)

Revision ID: 0001
Revises:
Create Date: 2026-12-16 02:45:45.446173
"""

from collections.abc import Sequence

import pgvector.sqlalchemy
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # vector: clause_chunks.embedding. pgcrypto: gen_random_uuid() on servers older than PG13.
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")
    op.create_table(
        "projects",
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("language", sa.Text(), nullable=False),
        sa.Column("config_key", sa.Text(), nullable=False),
        sa.Column("auto_publish", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("code IN ('VL', 'AT')", name=op.f("ck_projects_code_valid")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_projects")),
        sa.UniqueConstraint("code", name=op.f("uq_projects_code")),
    )
    op.create_table(
        "users",
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("role IN ('operator', 'reviewer')", name=op.f("ck_users_role_valid")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("email", name=op.f("uq_users_email")),
    )
    op.create_table(
        "documents",
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("folder", sa.Text(), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "role IN ('contract', 'license', 'model', 'regulatory_model', 'actuals', 'approval', 'notice', 'signed_terms', 'reference')",
            name=op.f("ck_documents_role_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f("fk_documents_project_id_projects")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_documents")),
    )
    op.create_index(op.f("ix_documents_project_id"), "documents", ["project_id"], unique=False)
    op.create_table(
        "runs",
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("run_no", sa.Text(), nullable=False),
        sa.Column("mode", sa.Text(), nullable=False),
        sa.Column(
            "apply_mock_defaults", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("tz", sa.Text(), nullable=False),
        sa.Column("reference_date", sa.Date(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("current_node", sa.Text(), nullable=True),
        sa.Column("current_input_set_id", sa.UUID(), nullable=True),
        sa.Column("missing", sa.ARRAY(sa.Text()), nullable=False),
        sa.Column("requested_by", sa.UUID(), nullable=False),
        sa.Column("parent_run_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("mode IN ('public', 'mock')", name=op.f("ck_runs_mode_valid")),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'waiting_review', 'waiting_supplement', 'waiting_publish', 'published', 'rejected', 'failed', 'invalidated')",
            name=op.f("ck_runs_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["parent_run_id"], ["runs.id"], name=op.f("fk_runs_parent_run_id_runs")
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f("fk_runs_project_id_projects")
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"], ["users.id"], name=op.f("fk_runs_requested_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_runs")),
    )
    op.create_index(op.f("ix_runs_project_id"), "runs", ["project_id"], unique=False)
    op.create_index(
        "uq_runs_active_project_mode_period",
        "runs",
        ["project_id", "mode", "period_start", "period_end"],
        unique=True,
        postgresql_where=sa.text(
            "status IN ('queued', 'running', 'waiting_review', 'waiting_supplement', 'waiting_publish')"
        ),
    )
    op.create_table(
        "uploads",
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("s3_key", sa.Text(), nullable=False),
        sa.Column("filename", sa.Text(), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("mime", sa.Text(), nullable=False),
        sa.Column("issued_by", sa.UUID(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["issued_by"], ["users.id"], name=op.f("fk_uploads_issued_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f("fk_uploads_project_id_projects")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_uploads")),
    )
    op.create_table(
        "approvals",
        sa.Column("target_kind", sa.Text(), nullable=False),
        sa.Column("target_id", sa.UUID(), nullable=False),
        sa.Column("approved_by", sa.UUID(), nullable=False),
        sa.Column("scope", sa.Text(), nullable=False),
        sa.Column("run_id", sa.UUID(), nullable=True),
        sa.Column("basis_clause_hashes", sa.ARRAY(sa.Text()), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_reason", sa.Text(), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("scope IN ('long_term', 'run')", name=op.f("ck_approvals_scope_valid")),
        sa.CheckConstraint(
            "target_kind IN ('rule', 'mapping')", name=op.f("ck_approvals_target_kind_valid")
        ),
        sa.ForeignKeyConstraint(
            ["approved_by"], ["users.id"], name=op.f("fk_approvals_approved_by_users")
        ),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_approvals_run_id_runs")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_approvals")),
    )
    op.create_index(op.f("ix_approvals_run_id"), "approvals", ["run_id"], unique=False)
    op.create_table(
        "audit_events",
        sa.Column("run_id", sa.UUID(), nullable=True),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("event", sa.Text(), nullable=False),
        sa.Column("target", sa.Text(), nullable=True),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_audit_events_run_id_runs")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_events")),
    )
    op.create_index(op.f("ix_audit_events_run_id"), "audit_events", ["run_id"], unique=False)
    op.create_table(
        "coverage_reports",
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("input_set_id", sa.UUID(), nullable=False),
        sa.Column("slot_template_version", sa.Text(), nullable=False),
        sa.Column("by_type", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.id"], name=op.f("fk_coverage_reports_run_id_runs")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_coverage_reports")),
    )
    op.create_index(
        op.f("ix_coverage_reports_run_id"), "coverage_reports", ["run_id"], unique=False
    )
    op.create_table(
        "document_versions",
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("version_label", sa.Text(), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=True),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.Column("language", sa.Text(), nullable=False),
        sa.Column("is_mock", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("redistributable", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("s3_key", sa.Text(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("mime", sa.Text(), nullable=False),
        sa.Column("ingest_status", sa.Text(), server_default="queued", nullable=False),
        sa.Column("text_extractable", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("uploaded_by", sa.UUID(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "ingest_status IN ('queued', 'running', 'done', 'failed')",
            name=op.f("ck_document_versions_ingest_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name=op.f("fk_document_versions_document_id_documents"),
        ),
        sa.ForeignKeyConstraint(
            ["uploaded_by"], ["users.id"], name=op.f("fk_document_versions_uploaded_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document_versions")),
        sa.UniqueConstraint(
            "document_id", "sha256", name=op.f("uq_document_versions_document_id_sha256")
        ),
    )
    op.create_table(
        "jobs",
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("run_id", sa.UUID(), nullable=True),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.Text(), server_default="queued", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('run.start', 'run.resume', 'document.ingest')",
            name=op.f("ck_jobs_kind_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'done', 'failed')", name=op.f("ck_jobs_status_valid")
        ),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_jobs_run_id_runs")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_jobs")),
    )
    op.create_index("ix_jobs_status_created_at", "jobs", ["status", "created_at"], unique=False)
    op.create_table(
        "llm_calls",
        sa.Column("run_id", sa.UUID(), nullable=True),
        sa.Column("node", sa.Text(), nullable=True),
        sa.Column("task", sa.Text(), nullable=False),
        sa.Column("requested_model", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("prompt_version", sa.Text(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("cache_read_tokens", sa.Integer(), nullable=True),
        sa.Column("cache_write_tokens", sa.Integer(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("stop_reason", sa.Text(), nullable=True),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("cost_usd", sa.Numeric(), nullable=True),
        sa.Column("evidence_ids", sa.ARRAY(sa.Text()), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_llm_calls_run_id_runs")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_llm_calls")),
    )
    op.create_index(op.f("ix_llm_calls_run_id"), "llm_calls", ["run_id"], unique=False)
    op.create_table(
        "market_snapshots",
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("indicator", sa.Text(), nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("s3_key", sa.Text(), nullable=False),
        sa.Column("summary", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attribution", sa.Text(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "provider IN ('elexon')", name=op.f("ck_market_snapshots_provider_valid")
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.id"], name=op.f("fk_market_snapshots_run_id_runs")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_market_snapshots")),
    )
    op.create_index(
        op.f("ix_market_snapshots_run_id"), "market_snapshots", ["run_id"], unique=False
    )
    op.create_table(
        "report_drafts",
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("input_set_id", sa.UUID(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("sections", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("validation", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("edited_by", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["edited_by"], ["users.id"], name=op.f("fk_report_drafts_edited_by_users")
        ),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_report_drafts_run_id_runs")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_report_drafts")),
    )
    op.create_index(op.f("ix_report_drafts_run_id"), "report_drafts", ["run_id"], unique=False)
    op.create_table(
        "review_requests",
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("input_set_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("target_id", sa.UUID(), nullable=True),
        sa.Column("why", sa.Text(), nullable=False),
        sa.Column("options", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("impact", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('rule', 'mapping', 'interpretation', 'version_conflict', 'missing_type')",
            name=op.f("ck_review_requests_kind_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.id"], name=op.f("fk_review_requests_run_id_runs")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_requests")),
    )
    op.create_index(op.f("ix_review_requests_run_id"), "review_requests", ["run_id"], unique=False)
    op.create_table(
        "rule_versions",
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("slot_key", sa.Text(), nullable=False),
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("input_set_id", sa.UUID(), nullable=False),
        sa.Column("metric", sa.Text(), nullable=False),
        sa.Column("comparator", sa.Text(), nullable=False),
        sa.Column("threshold", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("period", sa.Text(), nullable=True),
        sa.Column("deductions", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("consequence", sa.Text(), nullable=True),
        sa.Column("formula_id", sa.Text(), nullable=False),
        sa.Column("input_refs", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("evidence_ids", sa.ARRAY(sa.Text()), nullable=False),
        sa.Column("basis_clause_hashes", sa.ARRAY(sa.Text()), nullable=False),
        sa.Column("quote", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("interpretations", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("author", sa.Text(), nullable=False),
        sa.Column("supersedes_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('reused', 'pending_approval', 'needs_human', 'run_approved', 'human_revised')",
            name=op.f("ck_rule_versions_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f("fk_rule_versions_project_id_projects")
        ),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_rule_versions_run_id_runs")),
        sa.ForeignKeyConstraint(
            ["supersedes_id"],
            ["rule_versions.id"],
            name=op.f("fk_rule_versions_supersedes_id_rule_versions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rule_versions")),
    )
    op.create_index(
        op.f("ix_rule_versions_project_id"), "rule_versions", ["project_id"], unique=False
    )
    op.create_index(op.f("ix_rule_versions_run_id"), "rule_versions", ["run_id"], unique=False)
    op.create_table(
        "run_steps",
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("input_set_id", sa.UUID(), nullable=False),
        sa.Column("node", sa.Text(), nullable=False),
        sa.Column("stage", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("summary", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'done', 'failed', 'skipped', 'waiting')",
            name=op.f("ck_run_steps_status_valid"),
        ),
        sa.CheckConstraint("stage BETWEEN 1 AND 3", name=op.f("ck_run_steps_stage_valid")),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_run_steps_run_id_runs")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_run_steps")),
        sa.UniqueConstraint(
            "run_id", "input_set_id", "node", name=op.f("uq_run_steps_run_id_input_set_id_node")
        ),
    )
    op.create_table(
        "actual_series",
        sa.Column("document_version_id", sa.UUID(), nullable=False),
        sa.Column("metric", sa.Text(), nullable=False),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("value", sa.Numeric(), nullable=True),
        sa.Column("unit", sa.Text(), nullable=True),
        sa.Column("flags", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["document_version_id"],
            ["document_versions.id"],
            name=op.f("fk_actual_series_document_version_id_document_versions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_actual_series")),
    )
    op.create_index(
        "ix_actual_series_version_metric_ts",
        "actual_series",
        ["document_version_id", "metric", "ts"],
        unique=False,
    )
    op.create_table(
        "clause_translations",
        sa.Column("text_hash", sa.Text(), nullable=False),
        sa.Column("target_lang", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("check_notes", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("llm_call_id", sa.UUID(), nullable=True),
        sa.Column("prompt_version", sa.Text(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'done', 'check_failed', 'failed')",
            name=op.f("ck_clause_translations_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["llm_call_id"],
            ["llm_calls.id"],
            name=op.f("fk_clause_translations_llm_call_id_llm_calls"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_clause_translations")),
        sa.UniqueConstraint(
            "text_hash",
            "target_lang",
            "prompt_version",
            name=op.f("uq_clause_translations_text_hash_target_lang_prompt_version"),
        ),
    )
    op.create_table(
        "clauses",
        sa.Column("document_version_id", sa.UUID(), nullable=False),
        sa.Column("clause_no", sa.Text(), nullable=False),
        sa.Column("heading", sa.Text(), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("text_hash", sa.Text(), nullable=False),
        sa.Column("language", sa.Text(), nullable=False),
        sa.Column("page_from", sa.Integer(), nullable=True),
        sa.Column("page_to", sa.Integer(), nullable=True),
        sa.Column("bbox", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "needs_source_check", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["document_version_id"],
            ["document_versions.id"],
            name=op.f("fk_clauses_document_version_id_document_versions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_clauses")),
        sa.UniqueConstraint(
            "document_version_id",
            "clause_no",
            name=op.f("uq_clauses_document_version_id_clause_no"),
        ),
    )
    op.create_index(op.f("ix_clauses_text_hash"), "clauses", ["text_hash"], unique=False)
    op.create_table(
        "findings",
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("input_set_id", sa.UUID(), nullable=False),
        sa.Column("rule_version_id", sa.UUID(), nullable=True),
        sa.Column("item_key", sa.Text(), nullable=False),
        sa.Column("stage", sa.Integer(), nullable=False),
        sa.Column("verdict", sa.Text(), nullable=False),
        sa.Column("reason_codes", sa.ARRAY(sa.Text()), nullable=False),
        sa.Column("flags", sa.ARRAY(sa.Text()), nullable=False),
        sa.Column("consistency", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("compliance", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("deviation", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("alert_policy_version", sa.Text(), nullable=True),
        sa.Column("next_test_date", sa.Date(), nullable=True),
        sa.Column(
            "overridden_by_review", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "flags <@ ARRAY['human_check', 'pending_approval', 'provisional', 'mock', 'unexplained']::text[]",
            name=op.f("ck_findings_flags_valid"),
        ),
        sa.CheckConstraint(
            "verdict IN ('normal', 'caution', 'suspected_breach', 'undeterminable')",
            name=op.f("ck_findings_verdict_valid"),
        ),
        sa.CheckConstraint("stage BETWEEN 1 AND 3", name=op.f("ck_findings_stage_valid")),
        sa.ForeignKeyConstraint(
            ["rule_version_id"],
            ["rule_versions.id"],
            name=op.f("fk_findings_rule_version_id_rule_versions"),
        ),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_findings_run_id_runs")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_findings")),
    )
    op.create_index(op.f("ix_findings_run_id"), "findings", ["run_id"], unique=False)
    op.create_table(
        "model_cells",
        sa.Column("document_version_id", sa.UUID(), nullable=False),
        sa.Column("sheet", sa.Text(), nullable=False),
        sa.Column("cell", sa.Text(), nullable=False),
        sa.Column("row_label", sa.Text(), nullable=True),
        sa.Column("value_num", sa.Numeric(), nullable=True),
        sa.Column("value_text", sa.Text(), nullable=True),
        sa.Column("formula", sa.Text(), nullable=True),
        sa.Column("unit", sa.Text(), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["document_version_id"],
            ["document_versions.id"],
            name=op.f("fk_model_cells_document_version_id_document_versions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_model_cells")),
    )
    op.create_index(
        op.f("ix_model_cells_document_version_id"),
        "model_cells",
        ["document_version_id"],
        unique=False,
    )
    op.create_table(
        "outage_events",
        sa.Column("document_version_id", sa.UUID(), nullable=False),
        sa.Column("outage_id", sa.Text(), nullable=False),
        sa.Column("start_ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("energy_mwh", sa.Numeric(), nullable=True),
        sa.Column("approval_doc_version_id", sa.UUID(), nullable=True),
        sa.Column("notice_doc_version_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["approval_doc_version_id"],
            ["document_versions.id"],
            name=op.f("fk_outage_events_approval_doc_version_id_document_versions"),
        ),
        sa.ForeignKeyConstraint(
            ["document_version_id"],
            ["document_versions.id"],
            name=op.f("fk_outage_events_document_version_id_document_versions"),
        ),
        sa.ForeignKeyConstraint(
            ["notice_doc_version_id"],
            ["document_versions.id"],
            name=op.f("fk_outage_events_notice_doc_version_id_document_versions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_outage_events")),
    )
    op.create_index(
        op.f("ix_outage_events_document_version_id"),
        "outage_events",
        ["document_version_id"],
        unique=False,
    )
    op.create_table(
        "publications",
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("report_draft_id", sa.UUID(), nullable=False),
        sa.Column("published_by", sa.Text(), nullable=False),
        sa.Column("s3_key", sa.Text(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["report_draft_id"],
            ["report_drafts.id"],
            name=op.f("fk_publications_report_draft_id_report_drafts"),
        ),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_publications_run_id_runs")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_publications")),
        sa.UniqueConstraint("run_id", "version", name=op.f("uq_publications_run_id_version")),
    )
    op.create_table(
        "review_decisions",
        sa.Column("request_id", sa.UUID(), nullable=True),
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("reviewer_id", sa.UUID(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "action IN ('approve', 'revise', 'reject', 'supplement', 'reject_run')",
            name=op.f("ck_review_decisions_action_valid"),
        ),
        sa.CheckConstraint(
            "length(btrim(reason, E' \\t\\r\\n')) > 0",
            name=op.f("ck_review_decisions_reason_not_blank"),
        ),
        sa.ForeignKeyConstraint(
            ["request_id"],
            ["review_requests.id"],
            name=op.f("fk_review_decisions_request_id_review_requests"),
        ),
        sa.ForeignKeyConstraint(
            ["reviewer_id"], ["users.id"], name=op.f("fk_review_decisions_reviewer_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.id"], name=op.f("fk_review_decisions_run_id_runs")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_decisions")),
    )
    op.create_index(
        op.f("ix_review_decisions_request_id"), "review_decisions", ["request_id"], unique=False
    )
    op.create_index(
        op.f("ix_review_decisions_run_id"), "review_decisions", ["run_id"], unique=False
    )
    op.create_table(
        "run_input_exclusions",
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("input_set_id", sa.UUID(), nullable=False),
        sa.Column("document_version_id", sa.UUID(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "reason IN ('not_valid_on_reference_date', 'mock_in_public_run', 'superseded')",
            name=op.f("ck_run_input_exclusions_reason_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["document_version_id"],
            ["document_versions.id"],
            name=op.f("fk_run_input_exclusions_document_version_id_document_versions"),
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.id"], name=op.f("fk_run_input_exclusions_run_id_runs")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_run_input_exclusions")),
    )
    op.create_index(
        op.f("ix_run_input_exclusions_run_id"), "run_input_exclusions", ["run_id"], unique=False
    )
    op.create_table(
        "run_inputs",
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("input_set_id", sa.UUID(), nullable=False),
        sa.Column("previous_input_set_id", sa.UUID(), nullable=True),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("document_version_id", sa.UUID(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("s3_key", sa.Text(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["document_version_id"],
            ["document_versions.id"],
            name=op.f("fk_run_inputs_document_version_id_document_versions"),
        ),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_run_inputs_run_id_runs")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_run_inputs")),
    )
    op.create_index(op.f("ix_run_inputs_run_id"), "run_inputs", ["run_id"], unique=False)
    op.create_table(
        "calc_records",
        sa.Column("finding_id", sa.UUID(), nullable=False),
        sa.Column("formula_id", sa.Text(), nullable=False),
        sa.Column("formula_version", sa.Text(), nullable=False),
        sa.Column("inputs", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("intermediates", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["finding_id"], ["findings.id"], name=op.f("fk_calc_records_finding_id_findings")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_calc_records")),
    )
    op.create_index(
        op.f("ix_calc_records_finding_id"), "calc_records", ["finding_id"], unique=False
    )
    op.create_table(
        "cell_mappings",
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("metric", sa.Text(), nullable=False),
        sa.Column("model_cell_id", sa.UUID(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("definition_note", sa.Text(), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('proposed', 'approved', 'run_approved')",
            name=op.f("ck_cell_mappings_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["model_cell_id"],
            ["model_cells.id"],
            name=op.f("fk_cell_mappings_model_cell_id_model_cells"),
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f("fk_cell_mappings_project_id_projects")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cell_mappings")),
    )
    op.create_index(
        op.f("ix_cell_mappings_project_id"), "cell_mappings", ["project_id"], unique=False
    )
    op.create_table(
        "checklist_items",
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("input_set_id", sa.UUID(), nullable=False),
        sa.Column("finding_id", sa.UUID(), nullable=False),
        sa.Column("status", sa.Text(), server_default="unchecked", nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("checked_by", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('unchecked', 'agreed', 'disagreed')",
            name=op.f("ck_checklist_items_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["checked_by"], ["users.id"], name=op.f("fk_checklist_items_checked_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["finding_id"], ["findings.id"], name=op.f("fk_checklist_items_finding_id_findings")
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.id"], name=op.f("fk_checklist_items_run_id_runs")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_checklist_items")),
    )
    op.create_index(op.f("ix_checklist_items_run_id"), "checklist_items", ["run_id"], unique=False)
    op.create_table(
        "clause_chunks",
        sa.Column("clause_id", sa.UUID(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("embedding", pgvector.sqlalchemy.vector.VECTOR(dim=1024), nullable=False),
        sa.Column("tsv", postgresql.TSVECTOR(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["clause_id"], ["clauses.id"], name=op.f("fk_clause_chunks_clause_id_clauses")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_clause_chunks")),
    )
    op.create_index(
        op.f("ix_clause_chunks_clause_id"), "clause_chunks", ["clause_id"], unique=False
    )
    op.create_index(
        "ix_clause_chunks_tsv", "clause_chunks", ["tsv"], unique=False, postgresql_using="gin"
    )
    op.create_table(
        "clause_labels",
        sa.Column("clause_id", sa.UUID(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Numeric(), nullable=True),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "source IN ('llm', 'human')", name=op.f("ck_clause_labels_source_valid")
        ),
        sa.ForeignKeyConstraint(
            ["clause_id"], ["clauses.id"], name=op.f("fk_clause_labels_clause_id_clauses")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_clause_labels")),
    )
    op.create_index(
        op.f("ix_clause_labels_clause_id"), "clause_labels", ["clause_id"], unique=False
    )
    op.create_table(
        "clause_refs",
        sa.Column("from_clause_id", sa.UUID(), nullable=False),
        sa.Column("to_clause_no", sa.Text(), nullable=False),
        sa.Column("to_clause_id", sa.UUID(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("broken", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("mismatch", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("suggested_target", sa.Text(), nullable=True),
        sa.Column("check_note", sa.Text(), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('definition', 'cross_ref')", name=op.f("ck_clause_refs_kind_valid")
        ),
        sa.ForeignKeyConstraint(
            ["from_clause_id"], ["clauses.id"], name=op.f("fk_clause_refs_from_clause_id_clauses")
        ),
        sa.ForeignKeyConstraint(
            ["to_clause_id"], ["clauses.id"], name=op.f("fk_clause_refs_to_clause_id_clauses")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_clause_refs")),
    )
    op.create_index(
        op.f("ix_clause_refs_from_clause_id"), "clause_refs", ["from_clause_id"], unique=False
    )
    op.create_table(
        "explanations",
        sa.Column("finding_id", sa.UUID(), nullable=False),
        sa.Column("factors", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("residual_ratio", sa.Numeric(), nullable=True),
        sa.Column("unexplained", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("forecast", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["finding_id"], ["findings.id"], name=op.f("fk_explanations_finding_id_findings")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_explanations")),
    )
    op.create_index(
        op.f("ix_explanations_finding_id"), "explanations", ["finding_id"], unique=False
    )
    op.create_table(
        "follow_ups",
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("finding_id", sa.UUID(), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("owner", sa.Text(), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["finding_id"], ["findings.id"], name=op.f("fk_follow_ups_finding_id_findings")
        ),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_follow_ups_run_id_runs")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_follow_ups")),
    )
    op.create_index(op.f("ix_follow_ups_run_id"), "follow_ups", ["run_id"], unique=False)
    op.create_table(
        "watchlist_proposals",
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("finding_id", sa.UUID(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("recheck_date", sa.Date(), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["finding_id"], ["findings.id"], name=op.f("fk_watchlist_proposals_finding_id_findings")
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.id"], name=op.f("fk_watchlist_proposals_run_id_runs")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_watchlist_proposals")),
    )
    op.create_index(
        op.f("ix_watchlist_proposals_run_id"), "watchlist_proposals", ["run_id"], unique=False
    )
    op.create_table(
        "hypotheses",
        sa.Column("explanation_id", sa.UUID(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("check", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "outcome IN ('supported', 'refuted', 'no_evidence', 'uncertain')",
            name=op.f("ck_hypotheses_outcome_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["explanation_id"],
            ["explanations.id"],
            name=op.f("fk_hypotheses_explanation_id_explanations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hypotheses")),
    )
    op.create_index(
        op.f("ix_hypotheses_explanation_id"), "hypotheses", ["explanation_id"], unique=False
    )
    op.create_table(
        "interpretation_results",
        sa.Column("finding_id", sa.UUID(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("calc_record_id", sa.UUID(), nullable=True),
        sa.Column("verdict", sa.Text(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "label IN ('A', 'B')", name=op.f("ck_interpretation_results_label_valid")
        ),
        sa.CheckConstraint(
            "verdict IN ('normal', 'caution', 'suspected_breach', 'undeterminable')",
            name=op.f("ck_interpretation_results_verdict_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["calc_record_id"],
            ["calc_records.id"],
            name=op.f("fk_interpretation_results_calc_record_id_calc_records"),
        ),
        sa.ForeignKeyConstraint(
            ["finding_id"],
            ["findings.id"],
            name=op.f("fk_interpretation_results_finding_id_findings"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_interpretation_results")),
    )
    op.create_index(
        op.f("ix_interpretation_results_finding_id"),
        "interpretation_results",
        ["finding_id"],
        unique=False,
    )
    op.create_table(
        "questions",
        sa.Column("explanation_id", sa.UUID(), nullable=False),
        sa.Column("to_role", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["explanation_id"],
            ["explanations.id"],
            name=op.f("fk_questions_explanation_id_explanations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_questions")),
    )
    op.create_index(
        op.f("ix_questions_explanation_id"), "questions", ["explanation_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_questions_explanation_id"), table_name="questions")
    op.drop_table("questions")
    op.drop_index(op.f("ix_interpretation_results_finding_id"), table_name="interpretation_results")
    op.drop_table("interpretation_results")
    op.drop_index(op.f("ix_hypotheses_explanation_id"), table_name="hypotheses")
    op.drop_table("hypotheses")
    op.drop_index(op.f("ix_watchlist_proposals_run_id"), table_name="watchlist_proposals")
    op.drop_table("watchlist_proposals")
    op.drop_index(op.f("ix_follow_ups_run_id"), table_name="follow_ups")
    op.drop_table("follow_ups")
    op.drop_index(op.f("ix_explanations_finding_id"), table_name="explanations")
    op.drop_table("explanations")
    op.drop_index(op.f("ix_clause_refs_from_clause_id"), table_name="clause_refs")
    op.drop_table("clause_refs")
    op.drop_index(op.f("ix_clause_labels_clause_id"), table_name="clause_labels")
    op.drop_table("clause_labels")
    op.drop_index("ix_clause_chunks_tsv", table_name="clause_chunks", postgresql_using="gin")
    op.drop_index(op.f("ix_clause_chunks_clause_id"), table_name="clause_chunks")
    op.drop_table("clause_chunks")
    op.drop_index(op.f("ix_checklist_items_run_id"), table_name="checklist_items")
    op.drop_table("checklist_items")
    op.drop_index(op.f("ix_cell_mappings_project_id"), table_name="cell_mappings")
    op.drop_table("cell_mappings")
    op.drop_index(op.f("ix_calc_records_finding_id"), table_name="calc_records")
    op.drop_table("calc_records")
    op.drop_index(op.f("ix_run_inputs_run_id"), table_name="run_inputs")
    op.drop_table("run_inputs")
    op.drop_index(op.f("ix_run_input_exclusions_run_id"), table_name="run_input_exclusions")
    op.drop_table("run_input_exclusions")
    op.drop_index(op.f("ix_review_decisions_run_id"), table_name="review_decisions")
    op.drop_index(op.f("ix_review_decisions_request_id"), table_name="review_decisions")
    op.drop_table("review_decisions")
    op.drop_table("publications")
    op.drop_index(op.f("ix_outage_events_document_version_id"), table_name="outage_events")
    op.drop_table("outage_events")
    op.drop_index(op.f("ix_model_cells_document_version_id"), table_name="model_cells")
    op.drop_table("model_cells")
    op.drop_index(op.f("ix_findings_run_id"), table_name="findings")
    op.drop_table("findings")
    op.drop_index(op.f("ix_clauses_text_hash"), table_name="clauses")
    op.drop_table("clauses")
    op.drop_table("clause_translations")
    op.drop_index("ix_actual_series_version_metric_ts", table_name="actual_series")
    op.drop_table("actual_series")
    op.drop_table("run_steps")
    op.drop_index(op.f("ix_rule_versions_run_id"), table_name="rule_versions")
    op.drop_index(op.f("ix_rule_versions_project_id"), table_name="rule_versions")
    op.drop_table("rule_versions")
    op.drop_index(op.f("ix_review_requests_run_id"), table_name="review_requests")
    op.drop_table("review_requests")
    op.drop_index(op.f("ix_report_drafts_run_id"), table_name="report_drafts")
    op.drop_table("report_drafts")
    op.drop_index(op.f("ix_market_snapshots_run_id"), table_name="market_snapshots")
    op.drop_table("market_snapshots")
    op.drop_index(op.f("ix_llm_calls_run_id"), table_name="llm_calls")
    op.drop_table("llm_calls")
    op.drop_index("ix_jobs_status_created_at", table_name="jobs")
    op.drop_table("jobs")
    op.drop_table("document_versions")
    op.drop_index(op.f("ix_coverage_reports_run_id"), table_name="coverage_reports")
    op.drop_table("coverage_reports")
    op.drop_index(op.f("ix_audit_events_run_id"), table_name="audit_events")
    op.drop_table("audit_events")
    op.drop_index(op.f("ix_approvals_run_id"), table_name="approvals")
    op.drop_table("approvals")
    op.drop_table("uploads")
    op.drop_index(
        "uq_runs_active_project_mode_period",
        table_name="runs",
        postgresql_where=sa.text(
            "status IN ('queued', 'running', 'waiting_review', 'waiting_supplement', 'waiting_publish')"
        ),
    )
    op.drop_index(op.f("ix_runs_project_id"), table_name="runs")
    op.drop_table("runs")
    op.drop_index(op.f("ix_documents_project_id"), table_name="documents")
    op.drop_table("documents")
    op.drop_table("users")
    op.drop_table("projects")
    # Extensions are left installed: other schemas in the same database may use them.
