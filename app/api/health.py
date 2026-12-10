"""Healthcheck endpoints (/health and /healthz) for Cloud Run readiness and liveness probes."""

from fastapi import APIRouter, Request

router = APIRouter(tags=["health"])


@router.get("/health")
@router.get("/healthz")
def health(request: Request) -> dict[str, object]:
    """Return service health and active backend configuration."""
    settings = request.app.state.settings
    gemini = request.app.state.gemini
    return {
        "status": "ok",
        "storage_backend": settings.storage_backend,
        "gemini_live": bool(gemini.is_live),
    }
