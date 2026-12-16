"""04 §2.2 uploads, documents, clauses, model cells, actuals."""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import BigInteger, Index, UniqueConstraint
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from covlens.db.base import Base, IdMixin, fk, flag, in_check, jsonb, values_of
from covlens.domain.types import DocumentRole

INGEST_STATUSES = ("queued", "running", "done", "failed")
TRANSLATION_STATUSES = ("pending", "done", "check_failed", "failed")
CLAUSE_REF_KINDS = ("definition", "cross_ref")
CLAUSE_LABEL_SOURCES = ("llm", "human")
CELL_MAPPING_STATUSES = ("proposed", "approved", "run_approved")
EMBEDDING_DIM = 1024


class Upload(IdMixin, Base):
    __tablename__ = "uploads"

    project_id: Mapped[uuid.UUID] = fk("projects")
    s3_key: Mapped[str]
    filename: Mapped[str]
    size: Mapped[int] = mapped_column(BigInteger)
    mime: Mapped[str]
    issued_by: Mapped[uuid.UUID] = fk("users")
    expires_at: Mapped[dt.datetime]
    used: Mapped[bool] = flag()


class Document(IdMixin, Base):
    __tablename__ = "documents"
    __table_args__ = (in_check("role", values_of(DocumentRole)),)

    project_id: Mapped[uuid.UUID] = fk("projects", index=True)
    role: Mapped[str]
    folder: Mapped[str | None]
    title: Mapped[str]
    source_url: Mapped[str | None]


class DocumentVersion(IdMixin, Base):
    __tablename__ = "document_versions"
    __table_args__ = (
        UniqueConstraint("document_id", "sha256"),
        in_check("ingest_status", INGEST_STATUSES),
    )

    document_id: Mapped[uuid.UUID] = fk("documents")
    version_label: Mapped[str]
    valid_from: Mapped[dt.date | None]
    valid_to: Mapped[dt.date | None]
    language: Mapped[str]
    is_mock: Mapped[bool] = flag()
    redistributable: Mapped[bool] = flag()
    s3_key: Mapped[str]
    sha256: Mapped[str]
    size: Mapped[int] = mapped_column(BigInteger)
    mime: Mapped[str]
    ingest_status: Mapped[str] = mapped_column(server_default="queued")
    text_extractable: Mapped[bool] = flag(True)
    uploaded_by: Mapped[uuid.UUID | None] = fk("users", nullable=True)
    note: Mapped[str | None]


class Clause(IdMixin, Base):
    __tablename__ = "clauses"
    __table_args__ = (UniqueConstraint("document_version_id", "clause_no"),)

    document_version_id: Mapped[uuid.UUID] = fk("document_versions")
    clause_no: Mapped[str]
    heading: Mapped[str | None]
    text: Mapped[str]
    text_hash: Mapped[str] = mapped_column(index=True)
    language: Mapped[str]
    page_from: Mapped[int | None]
    page_to: Mapped[int | None]
    bbox: Mapped[Any | None] = jsonb(nullable=True)
    needs_source_check: Mapped[bool] = flag()


class ClauseTranslation(IdMixin, Base):
    __tablename__ = "clause_translations"
    __table_args__ = (
        UniqueConstraint("text_hash", "target_lang", "prompt_version"),
        in_check("status", TRANSLATION_STATUSES),
    )

    text_hash: Mapped[str]
    target_lang: Mapped[str]
    text: Mapped[str | None]
    status: Mapped[str]
    check_notes: Mapped[Any | None] = jsonb(nullable=True)
    llm_call_id: Mapped[uuid.UUID | None] = fk("llm_calls", nullable=True)
    prompt_version: Mapped[str]


class ClauseChunk(IdMixin, Base):
    __tablename__ = "clause_chunks"
    __table_args__ = (Index("ix_clause_chunks_tsv", "tsv", postgresql_using="gin"),)

    clause_id: Mapped[uuid.UUID] = fk("clauses", index=True, ondelete="CASCADE")
    seq: Mapped[int]
    text: Mapped[str]
    embedding: Mapped[Any] = mapped_column(Vector(EMBEDDING_DIM))
    tsv: Mapped[Any] = mapped_column(TSVECTOR)


class ClauseRef(IdMixin, Base):
    __tablename__ = "clause_refs"
    __table_args__ = (in_check("kind", CLAUSE_REF_KINDS),)

    from_clause_id: Mapped[uuid.UUID] = fk("clauses", index=True, ondelete="CASCADE")
    to_clause_no: Mapped[str]
    to_clause_id: Mapped[uuid.UUID | None] = fk("clauses", nullable=True, ondelete="SET NULL")
    kind: Mapped[str]
    broken: Mapped[bool] = flag()
    mismatch: Mapped[bool] = flag()
    suggested_target: Mapped[str | None]
    check_note: Mapped[str | None]


class ClauseLabel(IdMixin, Base):
    __tablename__ = "clause_labels"
    __table_args__ = (in_check("source", CLAUSE_LABEL_SOURCES),)

    clause_id: Mapped[uuid.UUID] = fk("clauses", index=True, ondelete="CASCADE")
    label: Mapped[str]
    confidence: Mapped[Decimal | None]
    source: Mapped[str]


class ModelCell(IdMixin, Base):
    __tablename__ = "model_cells"

    document_version_id: Mapped[uuid.UUID] = fk("document_versions", index=True)
    sheet: Mapped[str]
    cell: Mapped[str]
    row_label: Mapped[str | None]
    value_num: Mapped[Decimal | None]
    value_text: Mapped[str | None]
    formula: Mapped[str | None]
    unit: Mapped[str | None]


class CellMapping(IdMixin, Base):
    __tablename__ = "cell_mappings"
    __table_args__ = (in_check("status", CELL_MAPPING_STATUSES),)

    project_id: Mapped[uuid.UUID] = fk("projects", index=True)
    metric: Mapped[str]
    model_cell_id: Mapped[uuid.UUID] = fk("model_cells")
    status: Mapped[str]
    definition_note: Mapped[str | None]


class ActualSeries(IdMixin, Base):
    __tablename__ = "actual_series"
    __table_args__ = (
        Index("ix_actual_series_version_metric_ts", "document_version_id", "metric", "ts"),
    )

    document_version_id: Mapped[uuid.UUID] = fk("document_versions")
    metric: Mapped[str]
    ts: Mapped[dt.datetime]
    value: Mapped[Decimal | None]
    unit: Mapped[str | None]
    flags: Mapped[Any | None] = jsonb(nullable=True)


class OutageEvent(IdMixin, Base):
    __tablename__ = "outage_events"

    document_version_id: Mapped[uuid.UUID] = fk("document_versions", index=True)
    outage_id: Mapped[str]
    start_ts: Mapped[dt.datetime]
    end_ts: Mapped[dt.datetime]
    energy_mwh: Mapped[Decimal | None]
    approval_doc_version_id: Mapped[uuid.UUID | None] = fk("document_versions", nullable=True)
    notice_doc_version_id: Mapped[uuid.UUID | None] = fk("document_versions", nullable=True)
