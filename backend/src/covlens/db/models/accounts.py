"""04 §2.1 accounts and projects."""

import datetime as dt
from decimal import Decimal

from sqlalchemy import CheckConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from covlens.db.base import Base, IdMixin, flag, in_check, values_of
from covlens.domain.types import AssetType, CheckCycle, Country, Role, Strategy


class User(IdMixin, Base):
    __tablename__ = "users"
    __table_args__ = (in_check("role", values_of(Role)),)

    email: Mapped[str] = mapped_column(unique=True)
    password_hash: Mapped[str]
    role: Mapped[str]
    display_name: Mapped[str]


class Project(IdMixin, Base):
    """An asset. Profile and settings are NULL only on rows created before 0004 knew them."""

    __tablename__ = "projects"
    __table_args__ = (
        in_check("asset_type", values_of(AssetType)),
        in_check("strategy", values_of(Strategy)),
        in_check("country", values_of(Country)),
        in_check("check_cycle", values_of(CheckCycle)),
        CheckConstraint(
            "(capacity_value IS NULL) = (capacity_unit IS NULL)", name="capacity_both_or_none"
        ),
    )

    code: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    language: Mapped[str]
    config_key: Mapped[str]
    auto_publish: Mapped[bool] = flag()
    asset_type: Mapped[str | None]
    capacity_value: Mapped[Decimal | None]
    capacity_unit: Mapped[str | None]
    strategy: Mapped[str | None]
    country: Mapped[str | None]
    timezone: Mapped[str | None]
    description: Mapped[str | None]
    owner: Mapped[str | None]
    reviewer: Mapped[str | None]
    check_cycle: Mapped[str] = mapped_column(server_default="quarterly")
    archived: Mapped[bool] = flag()
    updated_at: Mapped[dt.datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now(), nullable=False, sort_order=9999
    )


__all__ = ["Project", "User"]
