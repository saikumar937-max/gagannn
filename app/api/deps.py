"""Shared FastAPI dependencies for orchestration, cookie/header auth, CSRF, and rate limits."""

from typing import Annotated

from fastapi import Cookie, Depends, Header, HTTPException, Request, Response, status

from app.agents.orchestrator import AgentOrchestrator
from app.config import CSRF_COOKIE_NAME, SESSION_COOKIE_NAME, Settings
from app.models.item import ItemRecord
from app.rate_limit import InMemoryRateLimiter
from app.repositories.base import RepositoryBundle
from app.security import generate_csrf_token, verify_csrf_token, verify_management_token


def get_settings_dep(request: Request) -> Settings:
    """Return application settings attached to FastAPI app state."""
    return request.app.state.settings  # type: ignore[no-any-return]


def get_repos(request: Request) -> RepositoryBundle:
    """Return repository bundle attached to FastAPI app state."""
    return request.app.state.repos  # type: ignore[no-any-return]


def get_orchestrator(request: Request) -> AgentOrchestrator:
    """Return the shared AgentOrchestrator attached to FastAPI app state."""
    return request.app.state.orchestrator  # type: ignore[no-any-return]


def get_report_limiter(request: Request) -> InMemoryRateLimiter:
    """Return rate limiter for report submission."""
    return request.app.state.report_limiter  # type: ignore[no-any-return]


def get_claim_limiter(request: Request) -> InMemoryRateLimiter:
    """Return rate limiter for claim and verification endpoints."""
    return request.app.state.claim_limiter  # type: ignore[no-any-return]


def get_desk_limiter(request: Request) -> InMemoryRateLimiter:
    """Return rate limiter for Security Desk passcode verification."""
    return request.app.state.desk_limiter  # type: ignore[no-any-return]


def parse_session_cookie(cookie_value: str | None) -> tuple[str, str] | None:
    """Parse '<item_id>:<raw_token>' from the HttpOnly session cookie."""
    if not cookie_value or ":" not in cookie_value:
        return None
    item_id, raw_token = cookie_value.split(":", 1)
    if not item_id or not raw_token:
        return None
    return item_id, raw_token


def set_session_cookies(
    response: Response,
    *,
    item_id: str,
    raw_token: str,
    settings: Settings,
    csrf_token: str | None = None,
) -> str:
    """Set HttpOnly/SameSite=Strict session cookie and readable CSRF cookie."""
    csrf_val = csrf_token or generate_csrf_token()
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=f"{item_id}:{raw_token}",
        httponly=True,
        secure=settings.is_production,
        samesite="strict",
        path="/",
        max_age=86400 * 14,
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_val,
        httponly=False,
        secure=settings.is_production,
        samesite="strict",
        path="/",
        max_age=86400 * 14,
    )
    return csrf_val


def ensure_csrf_cookie(request: Request, response: Response, settings: Settings) -> str:
    """Ensure a CSRF cookie exists for browser sessions and return its value."""
    existing = request.cookies.get(CSRF_COOKIE_NAME)
    if existing:
        return existing
    csrf_val = generate_csrf_token()
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_val,
        httponly=False,
        secure=settings.is_production,
        samesite="strict",
        path="/",
        max_age=86400 * 14,
    )
    return csrf_val


def require_csrf(
    request: Request,
    x_csrf_token: Annotated[str | None, Header()] = None,
) -> None:
    """Enforce double-submit CSRF validation whenever session or CSRF cookies are present."""
    csrf_cookie = request.cookies.get(CSRF_COOKIE_NAME)
    session_cookie = request.cookies.get(SESSION_COOKIE_NAME)
    if (csrf_cookie or session_cookie) and not verify_csrf_token(csrf_cookie, x_csrf_token):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Missing or invalid CSRF token.",
        )


def extract_token_for_item(
    item_id: str,
    x_report_token: Annotated[str | None, Header()] = None,
    session_cookie: Annotated[str | None, Cookie(alias=SESSION_COOKIE_NAME)] = None,
) -> str | None:
    """Extract management token from X-Report-Token header or HttpOnly session cookie."""
    if x_report_token:
        return x_report_token
    parsed = parse_session_cookie(session_cookie)
    if parsed and parsed[0] == item_id:
        return parsed[1]
    return None


def _extract_client_ip(request: Request) -> str:
    """Resolve client IP, respecting X-Forwarded-For behind Cloud Run proxy."""
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        first_hop = forwarded.split(",")[0].strip()
        if first_hop:
            return first_hop
    return request.client.host if request.client else "unknown"


def enforce_rate_limit(limiter: InMemoryRateLimiter, request: Request, bucket: str) -> None:
    """Raise HTTP 429 when client exceeds request quota."""
    client_host = _extract_client_ip(request)
    allowed, retry_after = limiter.check(f"{bucket}:{client_host}")
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Please wait a moment and try again.",
            headers={"Retry-After": str(retry_after)},
        )


def require_owner_item(
    item_id: str,
    repos: Annotated[RepositoryBundle, Depends(get_repos)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
    x_report_token: Annotated[str | None, Header()] = None,
    session_cookie: Annotated[str | None, Cookie(alias=SESSION_COOKIE_NAME)] = None,
) -> ItemRecord:
    """Load an item and verify the caller holds a valid management token via header or cookie."""
    item = repos.items.get(item_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found.")
    raw_token = extract_token_for_item(item_id, x_report_token, session_cookie)
    if not verify_management_token(raw_token, item.token_hash, settings.token_pepper):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Valid private management token or session cookie is required.",
        )
    return item
