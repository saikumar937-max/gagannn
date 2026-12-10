"""Strict DTO presenters ensuring private details, emails, and tokens never leak."""

from app.models.claim import ClaimPublicView, ClaimRecord
from app.models.enums import ReportType
from app.models.item import ItemRecord, OwnerItemView, PublicItemView
from app.models.match import MatchPublicView, MatchRecord
from app.models.notification import NotificationPublicView, NotificationRecord
from app.repositories.base import ItemRepository


def to_public_item_view(item: ItemRecord) -> PublicItemView:
    """Project an ItemRecord into a strictly redacted PublicItemView."""
    has_image = item.public_image_key is not None
    public_url = f"/api/media/{item.id}/public" if has_image else None
    summary = item.public_attributes.normalized_description or item.raw_description
    return PublicItemView(
        id=item.id,
        report_type=item.report_type,
        category=item.category,
        description_summary=summary,
        event_timestamp=item.event_timestamp,
        location=item.location,
        status=item.status,
        public_attributes=item.public_attributes,
        has_image=has_image,
        public_image_url=public_url,
        is_id_redacted=item.is_id_redacted,
        is_demo=item.is_demo,
        agent_log=item.agent_log,
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


def to_owner_item_view(item: ItemRecord) -> OwnerItemView:
    """Project an ItemRecord into an OwnerItemView for authenticated callers."""
    base = to_public_item_view(item)
    return OwnerItemView(
        **base.model_dump(),
        contact_name=item.contact_name,
        pickup_plan=item.pickup_plan,
        has_original_image=item.original_image_key is not None,
    )


def to_match_public_views(
    item: ItemRecord,
    matches: list[MatchRecord],
    items_repo: ItemRepository,
) -> list[MatchPublicView]:
    """Build public match cards, caching counterpart lookups to prevent duplicate reads."""
    counterpart_type = (
        ReportType.FOUND if item.report_type == ReportType.LOST else ReportType.LOST
    )
    by_id: dict[str, ItemRecord] = {
        rec.id: rec for rec in items_repo.list_all_by_type(counterpart_type)
    }
    views: list[MatchPublicView] = []
    for match in matches:
        cp_id = match.found_item_id if item.report_type == ReportType.LOST else match.lost_item_id
        counterpart = by_id.get(cp_id) or items_repo.get(cp_id)
        if counterpart is None:
            continue
        by_id[cp_id] = counterpart
        views.append(_build_match_view(match, counterpart))
    return views


def _build_match_view(match: MatchRecord, counterpart: ItemRecord) -> MatchPublicView:
    """Construct one redacted MatchPublicView from a MatchRecord and counterpart item."""
    return MatchPublicView(
        id=match.id,
        lost_item_id=match.lost_item_id,
        found_item_id=match.found_item_id,
        counterpart_id=counterpart.id,
        counterpart_category=counterpart.category,
        counterpart_location=counterpart.location,
        counterpart_timestamp=counterpart.event_timestamp,
        counterpart_summary=counterpart.public_attributes.normalized_description
        or counterpart.raw_description,
        counterpart_status=counterpart.status,
        counterpart_image_url=(
            f"/api/media/{counterpart.id}/public" if counterpart.public_image_key else None
        ),
        score=match.score,
        breakdown=match.breakdown,
        explanation=match.explanation,
        created_at=match.created_at,
    )


def to_claim_public_view(claim: ClaimRecord, max_attempts: int = 3) -> ClaimPublicView:
    """Project a ClaimRecord into a safe ClaimPublicView (demo answers only if is_demo)."""
    return ClaimPublicView(
        id=claim.id,
        match_id=claim.match_id,
        lost_item_id=claim.lost_item_id,
        found_item_id=claim.found_item_id,
        attempt_count=claim.attempt_count,
        attempts_remaining=max(0, max_attempts - claim.attempt_count),
        status=claim.status,
        questions=claim.questions,
        last_verdicts=claim.last_verdicts,
        overall_confidence=claim.overall_confidence,
        manual_review_flagged=claim.manual_review_flagged,
        summary_message=claim.summary_message,
        is_demo=claim.is_demo,
        demo_expected_answers=claim.demo_expected_answers if claim.is_demo else [],
        updated_at=claim.updated_at,
    )


def to_notification_public_view(notif: NotificationRecord) -> NotificationPublicView:
    """Project a NotificationRecord into a public response schema."""
    return NotificationPublicView(**notif.model_dump())
