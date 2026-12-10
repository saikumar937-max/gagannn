"""Security Desk endpoint for staff passcode verification and pickup handoff."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from app.agents.orchestrator import AgentOrchestrator, StaffPasscodeError
from app.agents.recovery import InvalidStateTransitionError
from app.api.deps import (
    enforce_rate_limit,
    get_desk_limiter,
    get_orchestrator,
    require_csrf,
)
from app.api.presenters import to_public_item_view
from app.models.claim import DeskConfirmRequest
from app.models.item import PublicItemView
from app.rate_limit import InMemoryRateLimiter

router = APIRouter(prefix="/api/desk", tags=["desk"])


class DeskConfirmResponse(BaseModel):
    """Confirmation payload returned when Security Desk completes an item return."""

    returned_count: int
    items: list[PublicItemView]
    message: str


@router.post("/confirm", response_model=DeskConfirmResponse, dependencies=[Depends(require_csrf)])
def confirm_desk_pickup(
    payload: DeskConfirmRequest,
    request: Request,
    orchestrator: Annotated[AgentOrchestrator, Depends(get_orchestrator)],
    limiter: Annotated[InMemoryRateLimiter, Depends(get_desk_limiter)],
) -> DeskConfirmResponse:
    """Verify staff passcode and pickup code to mark scheduled items as returned."""
    enforce_rate_limit(limiter, request, "desk_confirm")
    try:
        updated = orchestrator.confirm_return_by_pickup_code(
            pickup_code=payload.pickup_code,
            staff_passcode=payload.staff_passcode,
        )
    except StaffPasscodeError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except (ValueError, InvalidStateTransitionError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return DeskConfirmResponse(
        returned_count=len(updated),
        items=[to_public_item_view(item) for item in updated],
        message=f"Pickup code {payload.pickup_code.upper()} confirmed. Item marked returned.",
    )
