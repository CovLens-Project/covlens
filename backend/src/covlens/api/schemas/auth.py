from uuid import UUID

from covlens.api.schemas.common import ApiModel
from covlens.domain.types import Role


class LoginRequest(ApiModel):
    email: str
    password: str


class UserOut(ApiModel):
    id: UUID
    email: str
    display_name: str
    role: Role


class LoginResponse(ApiModel):
    token: str
    user: UserOut
