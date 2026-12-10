"""FastAPI application entrypoint, lifespan wiring, security headers, and static assets."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.agents.orchestrator import AgentOrchestrator, StaffPasscodeError
from app.agents.recovery import InvalidStateTransitionError
from app.api import (
    auth,
    claims,
    demo,
    desk,
    health,
    media,
    notifications,
    owner_pages,
    pages,
    reports,
)
from app.config import (
    RATE_LIMIT_CLAIMS_PER_MINUTE,
    RATE_LIMIT_DESK_PER_MINUTE,
    RATE_LIMIT_REPORTS_PER_MINUTE,
    Settings,
    get_settings,
)
from app.logging_config import configure_logging, get_logger
from app.rate_limit import InMemoryRateLimiter
from app.repositories import (
    InMemoryClaimRepository,
    InMemoryItemRepository,
    InMemoryMatchRepository,
    InMemoryMediaStorage,
    InMemoryNotificationRepository,
    RepositoryBundle,
)
from app.services.gemini_client import GeminiModelError, GeminiService
from app.services.image_service import ImageValidationError
from app.services.seed import seed_demo_data

logger = get_logger(__name__)
STATIC_DIR = Path(__file__).resolve().parent / "static"

_CSP_POLICY = (
    "default-src 'self'; "
    "img-src 'self' data: https://storage.googleapis.com; "
    "style-src 'self'; "
    "script-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'"
)


def _build_repositories(settings: Settings) -> RepositoryBundle:
    """Instantiate either Google Cloud Firestore/GCS or local in-memory repositories."""
    if settings.storage_backend.lower() == "gcp":
        from google.cloud import firestore, storage  # type: ignore[attr-defined]

        from app.repositories.firestore_repo import (
            FirestoreClaimRepository,
            FirestoreItemRepository,
            FirestoreMatchRepository,
            FirestoreNotificationRepository,
        )
        from app.repositories.storage import GCSMediaStorage

        fs_client = firestore.Client(
            project=settings.google_cloud_project or None,
            database=settings.firestore_database,
        )
        gcs_client = storage.Client(project=settings.google_cloud_project or None)
        return RepositoryBundle(
            items=FirestoreItemRepository(fs_client),
            matches=FirestoreMatchRepository(fs_client),
            claims=FirestoreClaimRepository(fs_client),
            notifications=FirestoreNotificationRepository(fs_client),
            media=GCSMediaStorage(gcs_client, settings.gcs_bucket_name),
        )
    return RepositoryBundle(
        items=InMemoryItemRepository(),
        matches=InMemoryMatchRepository(),
        claims=InMemoryClaimRepository(),
        notifications=InMemoryNotificationRepository(),
        media=InMemoryMediaStorage(),
    )


def _register_exception_handlers(application: FastAPI) -> None:
    """Register domain exception handlers mapping errors to clean HTTP JSON responses."""

    @application.exception_handler(ImageValidationError)
    async def image_error_handler(request: Request, exc: ImageValidationError) -> JSONResponse:
        return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content={"detail": str(exc)})

    @application.exception_handler(InvalidStateTransitionError)
    async def transition_error_handler(
        request: Request, exc: InvalidStateTransitionError
    ) -> JSONResponse:
        return JSONResponse(status_code=status.HTTP_409_CONFLICT, content={"detail": str(exc)})

    @application.exception_handler(StaffPasscodeError)
    async def passcode_error_handler(request: Request, exc: StaffPasscodeError) -> JSONResponse:
        return JSONResponse(status_code=status.HTTP_403_FORBIDDEN, content={"detail": str(exc)})

    @application.exception_handler(GeminiModelError)
    async def gemini_model_error_handler(request: Request, exc: GeminiModelError) -> JSONResponse:
        return JSONResponse(status_code=status.HTTP_502_BAD_GATEWAY, content={"detail": str(exc)})


def _register_security_middleware(application: FastAPI, cfg: Settings) -> None:
    """Attach CORS and strict HTTP security headers middleware."""
    application.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-Report-Token", "X-CSRF-Token"],
    )

    @application.middleware("http")
    async def security_headers_middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = _CSP_POLICY
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=()"
        if cfg.is_production:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if request.url.path.startswith("/static/"):
            response.headers.setdefault("Cache-Control", "public, max-age=3600")
        return response


def _init_app_state(
    application: FastAPI,
    cfg: Settings,
    repos: RepositoryBundle | None,
    gemini_client: object | None,
    seed_on_startup: bool,
) -> None:
    """Populate application state once; safe for both ASGI lifespan and serverless runtimes."""
    if hasattr(application.state, "repos"):
        return
    active_repos = repos or _build_repositories(cfg)
    gemini_service = GeminiService(settings=cfg, client=gemini_client)
    orchestrator = AgentOrchestrator(repos=active_repos, gemini=gemini_service, settings=cfg)
    application.state.settings = cfg
    application.state.repos = active_repos
    application.state.gemini = gemini_service
    application.state.orchestrator = orchestrator
    application.state.report_limiter = InMemoryRateLimiter(RATE_LIMIT_REPORTS_PER_MINUTE, 60)
    application.state.claim_limiter = InMemoryRateLimiter(RATE_LIMIT_CLAIMS_PER_MINUTE, 60)
    application.state.desk_limiter = InMemoryRateLimiter(RATE_LIMIT_DESK_PER_MINUTE, 60)
    if seed_on_startup:
        try:
            seed_demo_data(active_repos.items, orchestrator)
        except Exception as exc:
            logger.warning("Demo data seed skipped", extra={"extra_data": {"error": str(exc)}})
    logger.info(
        "Lost & Found Detective started",
        extra={"extra_data": {"backend": cfg.storage_backend, "gemini": gemini_service.is_live}},
    )


def _build_lifespan(
    cfg: Settings,
    repos: RepositoryBundle | None,
    gemini_client: object | None,
    seed_on_startup: bool,
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    """Create FastAPI lifespan context manager ensuring state is initialized."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        _init_app_state(app, cfg, repos, gemini_client, seed_on_startup)
        yield

    return lifespan


def create_app(
    settings: Settings | None = None,
    *,
    repos: RepositoryBundle | None = None,
    gemini_client: object | None = None,
    seed_on_startup: bool = True,
) -> FastAPI:
    """Build and configure the FastAPI application instance."""
    cfg = settings or get_settings()
    configure_logging(cfg.log_level)
    application = FastAPI(
        title="The Lost & Found Detective",
        description="AI-powered campus Lost & Found multi-agent recovery platform.",
        version="1.0.0",
        lifespan=_build_lifespan(cfg, repos, gemini_client, seed_on_startup),
    )
    _init_app_state(application, cfg, repos, gemini_client, seed_on_startup)
    _register_security_middleware(application, cfg)
    _register_exception_handlers(application)
    if STATIC_DIR.is_dir():
        application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    for router in (
        health.router,
        auth.router,
        demo.router,
        desk.router,
        pages.router,
        owner_pages.router,
        reports.router,
        claims.router,
        notifications.router,
        media.router,
    ):
        application.include_router(router)
    return application


app = create_app()
