"""Authenticated ownership claim and 3-question verification API routes."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.agents.orchestrator import AgentOrchestrator
from app.agents.recovery import InvalidStateTransitionError
from app.api.deps import (
    enforce_rate_limit,
    get_claim_limiter,
    get_orchestrator,
    get_repos,
    require_csrf,
    require_owner_item,
)
from app.api.presenters import to_claim_public_view
from app.models.claim import ClaimPublicView, ClaimSubmission
from app.models.enums import ReportType
from app.models.item import ItemRecord
from app.rate_limit import InMemoryRateLimiter
from app.repositories.base import RepositoryBundle

router = APIRouter(prefix="/api/reports", tags=["claims"])


@router.post(
    "/{item_id}/matches/{match_id}/claim",
    response_model=ClaimPublicView,
    dependencies=[Depends(require_csrf)],
)
def start_match_claim(
    match_id: str,
    request: Request,
    item: Annotated[ItemRecord, Depends(require_owner_item)],
    orchestrator: Annotated[AgentOrchestrator, Depends(get_orchestrator)],
    limiter: Annotated[InMemoryRateLimiter, Depends(get_claim_limiter)],
) -> ClaimPublicView:
    """Claim a match for a lost report and generate 3 non-revealing verification questions."""
    enforce_rate_limit(limiter, request, "claim_start")
    if item.report_type != ReportType.LOST:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only the owner of a lost-item report can claim a matched found item.",
        )
    try:
        claim = orchestrator.start_claim(item.id, match_id)
    except (ValueError, InvalidStateTransitionError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return to_claim_public_view(claim)


@router.post(
    "/{item_id}/matches/{match_id}/verify",
    response_model=ClaimPublicView,
    dependencies=[Depends(require_csrf)],
)
def submit_verification(
    match_id: str,
    submission: ClaimSubmission,
    request: Request,
    item: Annotated[ItemRecord, Depends(require_owner_item)],
    orchestrator: Annotated[AgentOrchestrator, Depends(get_orchestrator)],
    limiter: Annotated[InMemoryRateLimiter, Depends(get_claim_limiter)],
) -> ClaimPublicView:
    """Evaluate 3 ownership verification answers (max 3 attempts before security desk lock)."""
    enforce_rate_limit(limiter, request, "claim_verify")
    if item.report_type != ReportType.LOST:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only the owner of a lost-item report can verify ownership.",
        )
    try:
        claim = orchestrator.submit_verification_answers(item.id, match_id, submission.answers)
    except (ValueError, InvalidStateTransitionError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return to_claim_public_view(claim)


@router.get("/{item_id}/matches/{match_id}/claim", response_model=ClaimPublicView)
def get_claim_status(
    match_id: str,
    item: Annotated[ItemRecord, Depends(require_owner_item)],
    repos: Annotated[RepositoryBundle, Depends(get_repos)],
) -> ClaimPublicView:
    """Fetch current claim questions, attempt count, and verification outcome."""
    claim = repos.claims.get_by_lost_and_match(item.id, match_id)
    if claim is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Claim not started yet.")
    return to_claim_public_view(claim)
