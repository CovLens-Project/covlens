from fastapi import APIRouter, Depends, Request

from covlens import __version__
from covlens.api.errors import raise_not_implemented
from covlens.api.schemas.auth import LoginRequest, LoginResponse, UserOut
from covlens.api.schemas.common import ErrorResponse, HealthResponse
from covlens.api.security import bearer_scheme

ERR = {"model": ErrorResponse}

# Public: no Bearer requirement (05 §1).
public_router = APIRouter(tags=["system"])
# Everything else declares the Bearer scheme in OpenAPI.
protected_router = APIRouter(dependencies=[Depends(bearer_scheme)], responses={401: ERR, 403: ERR})


@public_router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse(status="ok", version=__version__)


@public_router.post("/auth/login", response_model=LoginResponse, responses={501: ERR, 401: ERR})
async def login(body: LoginRequest, request: Request) -> LoginResponse:
    raise_not_implemented(request)


@protected_router.get("/me", response_model=UserOut, tags=["system"], responses={501: ERR})
async def me(request: Request) -> UserOut:
    raise_not_implemented(request)
