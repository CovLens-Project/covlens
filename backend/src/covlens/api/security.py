"""Bearer authentication and the single role check (CLAUDE.md "Security", 05 §1)."""

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens.api.auth import TokenExpiredError, TokenInvalidError, decode_token
from covlens.api.deps import get_db
from covlens.api.errors import ApiError
from covlens.db.models.accounts import User
from covlens.domain.types import Role
from covlens.settings import get_settings

# auto_error=False so a missing header becomes our error shape instead of FastAPI's default.
bearer_scheme = HTTPBearer(auto_error=False, bearerFormat="JWT")

AUTH_REQUIRED = "AUTH_REQUIRED"
INVALID_TOKEN = "INVALID_TOKEN"  # noqa: S105 - error code, not a secret
TOKEN_EXPIRED = "TOKEN_EXPIRED"  # noqa: S105
INSUFFICIENT_ROLE = "INSUFFICIENT_ROLE"


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> User:
    if credentials is None:
        raise ApiError(401, AUTH_REQUIRED, "Authentication required")
    try:
        claims = decode_token(get_settings(), credentials.credentials)
    except TokenExpiredError:
        raise ApiError(401, TOKEN_EXPIRED, "Token has expired") from None
    except TokenInvalidError:
        raise ApiError(401, INVALID_TOKEN, "Invalid token") from None
    # The role in the token is not trusted: the database row decides.
    user = await db.scalar(select(User).where(User.id == claims.user_id))
    if user is None:
        raise ApiError(401, INVALID_TOKEN, "Invalid token")
    return user


def _allowed(roles: tuple[Role, ...]) -> frozenset[Role]:
    # 05 §1: a reviewer holds every operator permission.
    allowed = set(roles)
    if Role.OPERATOR in allowed:
        allowed.add(Role.REVIEWER)
    return frozenset(allowed)


def ensure_role(user: User, *roles: Role) -> None:
    """Raise 403 unless the user holds one of `roles` (or a role that implies it)."""
    allowed = _allowed(roles)
    if Role(user.role) not in allowed:
        raise ApiError(
            403,
            INSUFFICIENT_ROLE,
            "Role is not allowed for this endpoint",
            {"required": sorted(r.value for r in allowed)},
        )


def require_role(*roles: Role) -> Callable[..., Awaitable[User]]:
    """Dependency factory for whole endpoints; field-level rules call `ensure_role`."""

    async def check(user: Annotated[User, Depends(get_current_user)]) -> User:
        ensure_role(user, *roles)
        return user

    return check
