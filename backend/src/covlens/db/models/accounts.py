"""04 §2.1 accounts and projects."""

from sqlalchemy.orm import Mapped, mapped_column

from covlens.db.base import Base, IdMixin, flag, in_check, values_of
from covlens.domain.types import Role

PROJECT_CODES = ("VL", "AT")


class User(IdMixin, Base):
    __tablename__ = "users"
    __table_args__ = (in_check("role", values_of(Role)),)

    email: Mapped[str] = mapped_column(unique=True)
    password_hash: Mapped[str]
    role: Mapped[str]
    display_name: Mapped[str]


class Project(IdMixin, Base):
    __tablename__ = "projects"
    __table_args__ = (in_check("code", PROJECT_CODES),)

    code: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    language: Mapped[str]
    config_key: Mapped[str]
    auto_publish: Mapped[bool] = flag()


__all__ = ["PROJECT_CODES", "Project", "User"]
