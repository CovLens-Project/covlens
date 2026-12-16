"""FastAPI application. P1 routes are contract-only stubs (501) until F-02..F-05."""

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from covlens import __version__
from covlens.api.errors import register_error_handlers
from covlens.api.routes import (
    audit,
    dashboard,
    documents,
    follow_ups,
    projects,
    reports,
    review,
    rules,
    runs,
    system,
    uploads,
)
from covlens.logging import configure_logging
from covlens.settings import get_settings

# Imported for their route registrations on the shared protected router.
_ROUTE_MODULES = (
    audit,
    dashboard,
    documents,
    follow_ups,
    projects,
    reports,
    review,
    rules,
    runs,
    uploads,
)


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings)
    app = FastAPI(title="CovLens API", version=__version__)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )
    register_error_handlers(app)
    v1 = APIRouter(prefix="/v1")
    v1.include_router(system.public_router)
    v1.include_router(system.protected_router)
    app.include_router(v1)
    return app


app = create_app()
