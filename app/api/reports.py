"""Report creation, paginated public browsing, detail inspection, and return confirmation."""

from datetime import datetime
from typing import Annotated

from fastapi import (
    APIRouter,
    Cookie,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from pydantic import BaseModel, ValidationError

from app.agents.orchestrator import AgentOrchestrator
from app.agents.recovery import InvalidStateTransitionError
from app.api.deps import (
    enforce_rate_limit,
    extract_token_for_item,
    get_orchestrator,
    get_report_limiter,
    get_repos,
    get_settings_dep,
    require_csrf,
    require_owner_item,
    set_session_cookies,
)
from app.api.presenters import to_match_public_views, to_owner_item_view, to_public_item_view
from app.config import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    MAX_UPLOAD_BYTES,
    SESSION_COOKIE_NAME,
    Settings,
)
from app.models.enums import CampusLocation, ItemCategory, ReportType
from app.models.item import ItemCreate, ItemRecord, OwnerItemView, PublicItemView
from app.models.match import MatchPublicView
from app.rate_limit import InMemoryRateLimiter
from app.repositories.base import RepositoryBundle
from app.security import verify_management_token
from app.services.image_service import ImageValidationError

router = APIRouter(prefix="/api/reports", tags=["reports"])


class ReportCreateResponse(BaseModel):
    """Response returned once upon report creation with the fragment-based management link."""

    item: OwnerItemView
    management_token: str
    management_url: str


class ReportListResponse(BaseModel):
    """Paginated list of public report summaries."""

    items: list[PublicItemView]
    total: int
    offset: int
    limit: int


class ReportDetailResponse(BaseModel):
    """Public or owner report detail plus ranked matches."""

    item: PublicItemView | OwnerItemView
    is_owner: bool
    matches: list[MatchPublicView]


def _validate_item_create(
    report_type: ReportType,
    category: ItemCategory,
    description: str,
    event_timestamp: datetime,
    location: CampusLocation,
    contact_name: str,
    contact_email: str,
) -> ItemCreate:
    """Validate incoming multipart form fields; raises HTTPException(422) on failure."""
    try:
        return ItemCreate(
            report_type=report_type,
            category=category,
            description=description,
            event_timestamp=event_timestamp,
            location=location,
            contact_name=contact_name,
            contact_email=contact_email,
        )
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=exc.errors(include_url=False),
        ) from exc


async def _read_optional_photo(photo: UploadFile | None) -> bytes | None:
    """Read uploaded photo bytes up to MAX_UPLOAD_BYTES; raises HTTPException(400) if too large."""
    if photo is None or not photo.filename:
        return None
    raw_bytes = await photo.read(MAX_UPLOAD_BYTES + 1)
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Image exceeds the 5 MB upload limit.",
        )
    return raw_bytes


@router.post(
    "",
    response_model=ReportCreateResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
async def create_report(
    request: Request,
    response: Response,
    orchestrator: Annotated[AgentOrchestrator, Depends(get_orchestrator)],
    limiter: Annotated[InMemoryRateLimiter, Depends(get_report_limiter)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
    report_type: Annotated[ReportType, Form()],
    category: Annotated[ItemCategory, Form()],
    description: Annotated[str, Form()],
    event_timestamp: Annotated[datetime, Form()],
    location: Annotated[CampusLocation, Form()],
    contact_name: Annotated[str, Form()],
    contact_email: Annotated[str, Form()],
    photo: Annotated[UploadFile | None, File()] = None,
) -> ReportCreateResponse:
    """Submit a report, run Intake + inline Matching; raises HTTP 400/422/429 on error."""
    enforce_rate_limit(limiter, request, "create_report")
    payload = _validate_item_create(
        report_type, category, description, event_timestamp, location, contact_name, contact_email
    )
    raw_bytes = await _read_optional_photo(photo)
    try:
        saved_item, raw_token = orchestrator.submit_report(
            payload, raw_image_bytes=raw_bytes, run_matching=True
        )
    except ImageValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    set_session_cookies(response, item_id=saved_item.id, raw_token=raw_token, settings=settings)
    return ReportCreateResponse(
        item=to_owner_item_view(saved_item),
        management_token=raw_token,
        management_url=f"/reports/{saved_item.id}#token={raw_token}",
    )


@router.get("", response_model=ReportListResponse)
def list_reports(
    request: Request,
    repos: Annotated[RepositoryBundle, Depends(get_repos)],
    limiter: Annotated[InMemoryRateLimiter, Depends(get_report_limiter)],
    report_type: Annotated[ReportType | None, Query()] = None,
    category: Annotated[ItemCategory | None, Query()] = None,
    location: Annotated[CampusLocation | None, Query()] = None,
    date_from: Annotated[datetime | None, Query()] = None,
    date_to: Annotated[datetime | None, Query()] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
) -> ReportListResponse:
    """List redacted public reports with pagination and rate limiting."""
    enforce_rate_limit(limiter, request, "list_reports")
    items, total = repos.items.list_items(
        report_type=report_type,
        category=category,
        location=location,
        date_from=date_from,
        date_to=date_to,
        offset=offset,
        limit=limit,
    )
    return ReportListResponse(
        items=[to_public_item_view(item) for item in items],
        total=total,
        offset=offset,
        limit=limit,
    )


@router.get("/{item_id}", response_model=ReportDetailResponse)
def get_report_detail(
    item_id: str,
    repos: Annotated[RepositoryBundle, Depends(get_repos)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
    x_report_token: Annotated[str | None, Header()] = None,
    session_cookie: Annotated[str | None, Cookie(alias=SESSION_COOKIE_NAME)] = None,
) -> ReportDetailResponse:
    """Get redacted public or owner report detail; raises HTTP 404 when missing."""
    item = repos.items.get(item_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found.")
    raw_token = extract_token_for_item(item_id, x_report_token, session_cookie)
    is_owner = verify_management_token(raw_token, item.token_hash, settings.token_pepper)
    matches = repos.matches.list_for_item(item.id)
    view = to_owner_item_view(item) if is_owner else to_public_item_view(item)
    return ReportDetailResponse(
        item=view,
        is_owner=is_owner,
        matches=to_match_public_views(item, matches, repos.items),
    )


@router.post(
    "/{item_id}/pickup/confirm-return",
    response_model=OwnerItemView,
    dependencies=[Depends(require_csrf)],
)
def confirm_item_return(
    item: Annotated[ItemRecord, Depends(require_owner_item)],
    orchestrator: Annotated[AgentOrchestrator, Depends(get_orchestrator)],
) -> OwnerItemView:
    """Transition item from pickup_scheduled to returned; raises HTTP 409 on invalid state."""
    try:
        updated = orchestrator.confirm_return(item.id)
    except InvalidStateTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return to_owner_item_view(updated)
