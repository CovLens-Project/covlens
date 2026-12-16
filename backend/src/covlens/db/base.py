"""Declarative base, naming convention and shared column helpers (04 intro, §2)."""

import datetime as dt
import uuid
from collections.abc import Iterable
from enum import StrEnum
from typing import Any, ClassVar

from sqlalchemy import (
    ARRAY,
    CheckConstraint,
    DateTime,
    ForeignKey,
    MetaData,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    # Plain `str` is `text`, datetimes are timestamptz (UTC), list[str] is text[].
    type_annotation_map: ClassVar[dict[Any, Any]] = {
        str: Text,
        dt.datetime: DateTime(timezone=True),
        uuid.UUID: UUID(as_uuid=True),
        dict[str, Any]: JSONB,
        list[str]: ARRAY(Text),
    }


class IdMixin:
    """Every table has `id uuid PK` and `created_at timestamptz` (04 intro)."""

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    created_at: Mapped[dt.datetime] = mapped_column(
        server_default=func.now(), nullable=False, sort_order=9999
    )


def values_of(*sources: Iterable[Any]) -> list[str]:
    """Allowed CHECK values from enums (StrEnum classes) or plain string constants."""
    out: list[str] = []
    for src in sources:
        for item in src:
            out.append(item.value if isinstance(item, StrEnum) else str(item))
    return out


def _quoted(values: Iterable[str]) -> str:
    return ", ".join("'" + v.replace("'", "''") + "'" for v in values)


def in_check(column: str, values: Iterable[str]) -> CheckConstraint:
    """Status/kind columns are text + CHECK, not PG enum types, so values can evolve."""
    return CheckConstraint(f"{column} IN ({_quoted(values)})", name=f"{column}_valid")


def array_in_check(column: str, values: Iterable[str]) -> CheckConstraint:
    return CheckConstraint(f"{column} <@ ARRAY[{_quoted(values)}]::text[]", name=f"{column}_valid")


def fk(
    target: str, *, nullable: bool = False, index: bool = False, ondelete: str | None = None
) -> Mapped[Any]:
    """FK column to `<target>.id`; `ondelete` is the SQL action ("CASCADE", "SET NULL")."""
    return mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{target}.id", ondelete=ondelete),
        nullable=nullable,
        index=index,
    )


def text_array(*, nullable: bool = False) -> Mapped[Any]:
    return mapped_column(ARRAY(Text), nullable=nullable)


def jsonb(*, nullable: bool = False) -> Mapped[Any]:
    return mapped_column(JSONB, nullable=nullable)


def flag(default: bool = False) -> Mapped[Any]:
    return mapped_column(server_default=text("true" if default else "false"), nullable=False)
