import logging
from typing import Annotated

import anyio.to_thread
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from covlens import __version__
from covlens.api.auth import (
    email_digest,
    issue_token,
    normalize_email,
    verify_against_dummy,
    verify_password,
)
from covlens.api.deps import get_db
from covlens.api.errors import ApiError
from covlens.api.schemas.auth import LoginRequest, LoginResponse, UserOut
from covlens.api.schemas.common import ErrorResponse, HealthResponse
from covlens.api.security import get_current_user
from covlens.db.models.accounts import User
from covlens.domain.types import Role
from covlens.settings import get_settings

logger = logging.getLogger(__name__)

ERR = {"model": ErrorResponse}

# Public: no Bearer requirement (05 §1).
public_router = APIRouter(tags=["system"])
# Everything else requires a valid token; the dependency also declares the Bearer scheme.
protected_router = APIRouter(
    dependencies=[Depends(get_current_user)], responses={401: ERR, 403: ERR}
)


def to_user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id, email=user.email, display_name=user.display_name, role=Role(user.role)
    )


@public_router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse(status="ok", version=__version__)


@public_router.post("/auth/login", response_model=LoginResponse, responses={401: ERR})
async def login(body: LoginRequest, db: Annotated[AsyncSession, Depends(get_db)]) -> LoginResponse:
    user = await db.scalar(select(User).where(User.email == normalize_email(body.email)))
    # Argon2 is CPU-bound; keep it off the event loop. Unknown emails still pay one verification.
    if user is None:
        await anyio.to_thread.run_sync(verify_against_dummy, body.password)
        ok = False
    else:
        ok = await anyio.to_thread.run_sync(verify_password, user.password_hash, body.password)
    if user is None or not ok:
        logger.info("login failed", extra={"email_hash": email_digest(body.email)})
        # Same code and message for both causes so the response does not reveal which emails exist.
        raise ApiError(401, "INVALID_CREDENTIALS", "Email or password is incorrect")
    logger.info("login succeeded", extra={"user_id": str(user.id)})
    token = issue_token(get_settings(), user.id, Role(user.role))
    return LoginResponse(token=token, user=to_user_out(user))


@protected_router.get("/me", response_model=UserOut, tags=["system"])
async def me(user: Annotated[User, Depends(get_current_user)]) -> UserOut:
    return to_user_out(user)
