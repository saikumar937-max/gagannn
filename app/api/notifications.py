"""Owner-authenticated notifications API route."""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import get_repos, require_owner_item
from app.api.presenters import to_notification_public_view
from app.models.item import ItemRecord
from app.models.notification import NotificationPublicView
from app.repositories.base import RepositoryBundle

router = APIRouter(prefix="/api/reports", tags=["notifications"])


@router.get("/{item_id}/notifications", response_model=list[NotificationPublicView])
def list_report_notifications(
    item: Annotated[ItemRecord, Depends(require_owner_item)],
    repos: Annotated[RepositoryBundle, Depends(get_repos)],
) -> list[NotificationPublicView]:
    """Return notifications belonging to the authenticated report owner."""
    records = repos.notifications.list_for_item(item.id)
    return [to_notification_public_view(notif) for notif in records]
