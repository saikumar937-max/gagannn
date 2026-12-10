"""Token-fragment to HttpOnly session cookie exchange endpoint."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field

from app.api.deps import get_repos, get_settings_dep, set_session_cookies
from app.config import Settings
from app.repositories.base import RepositoryBundle
from app.security import verify_management_token

router = APIRouter(prefix="/api/auth", tags=["auth"])


class SessionExchangeRequest(BaseModel):
    """Payload sent by browser JS after extracting token from URL fragment."""

    item_id: str = Field(min_length=3, max_length=64)
    token: str = Field(min_length=8, max_length=128)


class SessionExchangeResponse(BaseModel):
    """Confirmation returned after setting HttpOnly session and CSRF cookies."""

    authenticated: bool
    item_id: str


@router.post("/session", response_model=SessionExchangeResponse)
def exchange_token_for_cookie(
    payload: SessionExchangeRequest,
    response: Response,
    repos: Annotated[RepositoryBundle, Depends(get_repos)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> SessionExchangeResponse:
    """Exchange a management token from URL fragment for an HttpOnly, SameSite=Strict cookie."""
    item = repos.items.get(payload.item_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found.")
    if not verify_management_token(payload.token, item.token_hash, settings.token_pepper):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid management token.",
        )

    set_session_cookies(
        response,
        item_id=item.id,
        raw_token=payload.token,
        settings=settings,
    )
    return SessionExchangeResponse(authenticated=True, item_id=item.id)
