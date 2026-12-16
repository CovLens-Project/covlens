"""FastAPI application. Only /v1/health exists in the skeleton; routes arrive with F-01..F-06."""

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from covlens import __version__
from covlens.settings import get_settings


class HealthResponse(BaseModel):
    status: str
    version: str


router = APIRouter(prefix="/v1")


@router.get("/health", response_model=HealthResponse, tags=["system"])
async def health() -> HealthResponse:
    return HealthResponse(status="ok", version=__version__)


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="CovLens API", version=__version__)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )
    app.include_router(router)
    return app


app = create_app()
