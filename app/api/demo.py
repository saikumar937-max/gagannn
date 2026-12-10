"""Isolated 2-minute interactive demo shortcut endpoint."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel

from app.agents.orchestrator import AgentOrchestrator
from app.api.deps import (
    enforce_rate_limit,
    get_orchestrator,
    get_report_limiter,
    get_settings_dep,
    require_csrf,
    set_session_cookies,
)
from app.config import Settings
from app.rate_limit import InMemoryRateLimiter

router = APIRouter(prefix="/api/demo", tags=["demo"])


class DemoStartResponse(BaseModel):
    """Redirect target and metadata for an isolated demo claim journey."""

    lost_item_id: str
    match_id: str
    claim_url: str


@router.post("/start", response_model=DemoStartResponse, dependencies=[Depends(require_csrf)])
def start_demo_journey(
    request: Request,
    response: Response,
    orchestrator: Annotated[AgentOrchestrator, Depends(get_orchestrator)],
    limiter: Annotated[InMemoryRateLimiter, Depends(get_report_limiter)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> DemoStartResponse:
    """Create a fresh, isolated fake lost/found pair & claim and authenticate the browser."""
    enforce_rate_limit(limiter, request, "demo_start")
    lost_item, raw_token, match, _claim = orchestrator.create_demo_journey()
    set_session_cookies(
        response,
        item_id=lost_item.id,
        raw_token=raw_token,
        settings=settings,
    )
    return DemoStartResponse(
        lost_item_id=lost_item.id,
        match_id=match.id,
        claim_url=f"/reports/{lost_item.id}/claim/{match.id}",
    )
