"""Notification record and API view models."""

from datetime import UTC, datetime

from pydantic import BaseModel, Field

from app.models.enums import NotificationType


class NotificationRecord(BaseModel):
    """Stored notification targeted to a specific report owner."""

    id: str
    item_id: str
    notification_type: NotificationType
    title: str = Field(min_length=2, max_length=120)
    message: str = Field(min_length=2, max_length=400)
    related_match_id: str | None = None
    read: bool = False
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class NotificationPublicView(BaseModel):
    """Notification payload returned to an authenticated report owner."""

    id: str
    item_id: str
    notification_type: NotificationType
    title: str
    message: str
    related_match_id: str | None = None
    read: bool
    created_at: datetime
