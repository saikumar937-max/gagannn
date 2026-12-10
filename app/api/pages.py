"""Public and report-browse server-rendered HTML routes."""

from datetime import datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.api.deps import (
    ensure_csrf_cookie,
    extract_token_for_item,
    get_repos,
    get_settings_dep,
    require_owner_item,
)
from app.api.presenters import to_match_public_views, to_owner_item_view, to_public_item_view
from app.config import DEFAULT_PAGE_SIZE, SESSION_COOKIE_NAME, Settings
from app.models.enums import CampusLocation, ItemCategory, ItemStatus, ReportType
from app.models.item import ItemRecord
from app.repositories.base import RepositoryBundle
from app.security import verify_management_token

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
templates.env.autoescape = True

router = APIRouter(tags=["pages"])
_STATS_CACHE: dict[tuple[int, int, int], dict[str, int]] = {}


def render_page(
    request: Request,
    template_name: str,
    context: dict[str, Any],
    settings: Settings,
) -> HTMLResponse:
    """Render Jinja2 template with active path and ensure a CSRF cookie is attached."""
    merged = {"current_path": request.url.path, **context}
    response = templates.TemplateResponse(request, template_name, merged)
    ensure_csrf_cookie(request, response, settings)
    return response


def _compute_home_stats(repos: RepositoryBundle) -> dict[str, int]:
    """Compute live dashboard metrics with lightweight instance/count caching."""
    cache_key = (id(repos.items), repos.items.count_all(), repos.matches.count_all())
    cached = _STATS_CACHE.get(cache_key)
    if cached is not None:
        return cached
    all_items, total_reports = repos.items.list_items(offset=0, limit=500)
    open_reports = sum(
        1
        for item in all_items
        if item.status not in (ItemStatus.RETURNED, ItemStatus.CLOSED, ItemStatus.EXPIRED)
    )
    items_returned = sum(1 for item in all_items if item.status == ItemStatus.RETURNED)
    stats = {
        "open_reports": open_reports,
        "total_reports": total_reports,
        "matches_made": cache_key[2],
        "items_returned": items_returned,
    }
    _STATS_CACHE[cache_key] = stats
    return stats


def _parse_browse_filters(
    category: str | None,
    location: str | None,
    date_from: str | None,
) -> tuple[ItemCategory | None, CampusLocation | None, datetime | None, str | None]:
    """Parse browse filter query parameters safely; returns error string on invalid inputs."""
    try:
        parsed_cat = ItemCategory(category) if category else None
        parsed_loc = CampusLocation(location) if location else None
        parsed_date = datetime.fromisoformat(date_from) if date_from else None
        return parsed_cat, parsed_loc, parsed_date, None
    except ValueError:
        return None, None, None, "One or more filter values were invalid and have been ignored."


@router.get("/", response_class=HTMLResponse)
def home_page(
    request: Request,
    repos: Annotated[RepositoryBundle, Depends(get_repos)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> HTMLResponse:
    """Render the home page with live stats, Try the demo CTA, and multi-agent overview."""
    recent_found, _ = repos.items.list_items(report_type=ReportType.FOUND, offset=0, limit=4)
    return render_page(
        request,
        "home.html",
        {
            "page_title": "The Lost & Found Detective",
            "stats": _compute_home_stats(repos),
            "recent_found": [to_public_item_view(item) for item in recent_found],
        },
        settings,
    )


@router.get("/report/lost", response_class=HTMLResponse)
def report_lost_page(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> HTMLResponse:
    """Render the Report Lost Item form."""
    return render_page(
        request,
        "report_form.html",
        {
            "page_title": "Report Lost Item",
            "report_type": ReportType.LOST.value,
            "categories": list(ItemCategory),
            "locations": list(CampusLocation),
        },
        settings,
    )


@router.get("/report/found", response_class=HTMLResponse)
def report_found_page(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> HTMLResponse:
    """Render the Report Found Item form."""
    return render_page(
        request,
        "report_form.html",
        {
            "page_title": "Report Found Item",
            "report_type": ReportType.FOUND.value,
            "categories": list(ItemCategory),
            "locations": list(CampusLocation),
        },
        settings,
    )


@router.get("/reports/{item_id}/created", response_class=HTMLResponse)
def report_created_page(
    request: Request,
    item: Annotated[ItemRecord, Depends(require_owner_item)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> HTMLResponse:
    """Render confirmation page showing private fragment management link instructions."""
    return render_page(
        request,
        "report_created.html",
        {
            "page_title": "Save Your Private Management Link",
            "item": to_owner_item_view(item),
            "management_path": f"/reports/{item.id}",
        },
        settings,
    )


@router.get("/browse", response_class=HTMLResponse)
def browse_found_page(
    request: Request,
    repos: Annotated[RepositoryBundle, Depends(get_repos)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
    category: Annotated[str | None, Query()] = None,
    location: Annotated[str | None, Query()] = None,
    date_from: Annotated[str | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
) -> HTMLResponse:
    """Render paginated public list of found items with validated filters."""
    cat, loc, dt, filter_error = _parse_browse_filters(category, location, date_from)
    items, total = repos.items.list_items(
        report_type=ReportType.FOUND,
        category=cat,
        location=loc,
        date_from=dt,
        offset=(page - 1) * DEFAULT_PAGE_SIZE,
        limit=DEFAULT_PAGE_SIZE,
    )
    ctx = {
        "page_title": "Browse Found Items",
        "items": [to_public_item_view(item) for item in items],
        "total": total,
        "page": page,
        "total_pages": max(1, (total + DEFAULT_PAGE_SIZE - 1) // DEFAULT_PAGE_SIZE),
        "categories": list(ItemCategory),
        "locations": list(CampusLocation),
        "selected_category": cat.value if cat else "",
        "selected_location": loc.value if loc else "",
        "selected_date_from": date_from if dt else "",
        "filter_error": filter_error,
    }
    return render_page(request, "browse.html", ctx, settings)


@router.get("/reports/{item_id}", response_class=HTMLResponse)
def report_detail_page(
    item_id: str,
    request: Request,
    repos: Annotated[RepositoryBundle, Depends(get_repos)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
    x_report_token: Annotated[str | None, Header()] = None,
    session_cookie: Annotated[str | None, Cookie(alias=SESSION_COOKIE_NAME)] = None,
) -> HTMLResponse:
    """Render report detail page; raises HTTP 404 when report is not found."""
    item = repos.items.get(item_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found.")
    raw_token = extract_token_for_item(item_id, x_report_token, session_cookie)
    is_owner = verify_management_token(raw_token, item.token_hash, settings.token_pepper)
    matches = repos.matches.list_for_item(item.id)
    view = to_owner_item_view(item) if is_owner else to_public_item_view(item)
    return render_page(
        request,
        "report_detail.html",
        {
            "page_title": f"Report {item.category.value} ({item.report_type.value.title()})",
            "item": view,
            "is_owner": is_owner,
            "matches": to_match_public_views(item, matches, repos.items),
        },
        settings,
    )


@router.get("/desk", response_class=HTMLResponse)
def security_desk_page(
    request: Request,
    repos: Annotated[RepositoryBundle, Depends(get_repos)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> HTMLResponse:
    """Render the Security Desk handoff page for confirming pickup codes."""
    all_found, _ = repos.items.list_items(
        report_type=ReportType.FOUND, offset=0, limit=DEFAULT_PAGE_SIZE * 4
    )
    awaiting_pickup = [
        to_public_item_view(item)
        for item in all_found
        if item.status == ItemStatus.PICKUP_SCHEDULED
    ]
    return render_page(
        request,
        "desk.html",
        {"page_title": "Campus Security Desk", "awaiting_pickup": awaiting_pickup},
        settings,
    )
