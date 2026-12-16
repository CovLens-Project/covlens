"""Password hashing and JWT issue/verify (02 §4 auth, D-14). No request or DB access here."""

import datetime as dt
import functools
import hashlib
import uuid
from dataclasses import dataclass

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from covlens.domain.types import Role
from covlens.settings import Settings

JWT_ALGORITHM = "HS256"

_hasher = PasswordHasher()


class TokenExpiredError(Exception):
    pass


class TokenInvalidError(Exception):
    pass


@dataclass(frozen=True)
class TokenClaims:
    user_id: uuid.UUID
    role: Role


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


@functools.cache
def _dummy_hash() -> str:
    return _hasher.hash("covlens-timing-equalizer")


def verify_against_dummy(password: str) -> None:
    """Burn one hash verification so an unknown email costs the same as a wrong password."""
    verify_password(_dummy_hash(), password)


def normalize_email(email: str) -> str:
    return email.strip().lower()


def email_digest(email: str) -> str:
    """Log-safe identifier for an email (logs carry hashes, not addresses)."""
    return hashlib.sha256(normalize_email(email).encode()).hexdigest()[:12]


def issue_token(
    settings: Settings, user_id: uuid.UUID, role: Role, now: dt.datetime | None = None
) -> str:
    issued = now or dt.datetime.now(dt.UTC)
    payload = {
        "sub": str(user_id),
        "role": role.value,
        "iat": int(issued.timestamp()),
        "exp": int((issued + dt.timedelta(hours=settings.jwt_ttl_hours)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret.get_secret_value(), algorithm=JWT_ALGORITHM)


def decode_token(settings: Settings, token: str) -> TokenClaims:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=[JWT_ALGORITHM],
            options={"require": ["sub", "exp", "iat", "role"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise TokenExpiredError from exc
    except jwt.PyJWTError as exc:
        raise TokenInvalidError from exc
    try:
        return TokenClaims(user_id=uuid.UUID(str(payload["sub"])), role=Role(payload["role"]))
    except ValueError as exc:
        raise TokenInvalidError from exc
