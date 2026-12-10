"""Owner-authenticated HTML routes for verification, notifications, and pickup."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse

from app.agents.orchestrator import AgentOrchestrator
from app.api.deps import get_orchestrator, get_repos, get_settings_dep, require_owner_item
from app.api.pages import render_page
from app.api.presenters import (
    to_claim_public_view,
    to_notification_public_view,
    to_owner_item_view,
)
from app.config import Settings
from app.models.enums import ReportType
from app.models.item import ItemRecord
from app.repositories.base import RepositoryBundle

router = APIRouter(tags=["owner_pages"])


@router.get("/reports/{item_id}/claim/{match_id}", response_class=HTMLResponse)
def claim_verify_page(
    match_id: str,
    request: Request,
    item: Annotated[ItemRecord, Depends(require_owner_item)],
    repos: Annotated[RepositoryBundle, Depends(get_repos)],
    orchestrator: Annotated[AgentOrchestrator, Depends(get_orchestrator)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> HTMLResponse:
    """Render the 3-question ownership verification page; raises HTTP 400/404 on invalid claim."""
    if item.report_type != ReportType.LOST:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Claims can only be initiated from the lost-item report.",
        )
    claim = repos.claims.get_by_lost_and_match(item.id, match_id)
    if claim is None:
        try:
            claim = orchestrator.start_claim(item.id, match_id)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return render_page(
        request,
        "claim.html",
        {
            "page_title": "Ownership Verification",
            "item": to_owner_item_view(item),
            "claim": to_claim_public_view(claim),
        },
        settings,
    )


@router.get("/reports/{item_id}/notifications", response_class=HTMLResponse)
def notifications_page(
    request: Request,
    item: Annotated[ItemRecord, Depends(require_owner_item)],
    repos: Annotated[RepositoryBundle, Depends(get_repos)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> HTMLResponse:
    """Render the owner's in-app notifications feed."""
    records = repos.notifications.list_for_item(item.id)
    return render_page(
        request,
        "notifications.html",
        {
            "page_title": "Report Notifications",
            "item": to_owner_item_view(item),
            "notifications": [to_notification_public_view(n) for n in records],
        },
        settings,
    )


@router.get("/reports/{item_id}/pickup", response_class=HTMLResponse)
def pickup_page(
    request: Request,
    item: Annotated[ItemRecord, Depends(require_owner_item)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> HTMLResponse:
    """Render the recovery pickup location and one-time pickup code page."""
    return render_page(
        request,
        "pickup.html",
        {"page_title": "Recovery & Pickup Plan", "item": to_owner_item_view(item)},
        settings,
    )
