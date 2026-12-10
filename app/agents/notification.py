"""Notification Agent: extensible interface for in-app and future external notifications."""

from abc import ABC, abstractmethod
from uuid import uuid4

from pydantic import BaseModel

from app.agents.base import BaseAgent, build_activity_entry
from app.models.agent_log import AgentActivityEntry
from app.models.enums import NotificationType
from app.models.notification import NotificationRecord
from app.repositories.base import NotificationRepository


class NotificationChannel(ABC):
    """Delivery channel abstraction (in-app Firestore now; email/push extensible later)."""

    @abstractmethod
    def send(self, notification: NotificationRecord) -> None:
        """Deliver notification through this channel."""


class InAppNotificationChannel(NotificationChannel):
    """Stores notifications in the configured NotificationRepository."""

    def __init__(self, repo: NotificationRepository) -> None:
        self.repo = repo

    def send(self, notification: NotificationRecord) -> None:
        self.repo.save(notification)


class NotificationInput(BaseModel):
    """Typed input for creating and delivering a report notification."""

    item_id: str
    notification_type: NotificationType
    title: str
    message: str
    related_match_id: str | None = None


class NotificationOutput(BaseModel):
    """Typed output returned by the Notification Agent."""

    notification: NotificationRecord
    activity_entry: AgentActivityEntry


class NotificationAgent(BaseAgent[NotificationInput, NotificationOutput]):
    """Dispatches notifications to report owners via registered notification channels."""

    name = "Notification Agent"

    def __init__(self, channels: list[NotificationChannel]) -> None:
        self.channels = channels

    def run(self, payload: NotificationInput) -> NotificationOutput:
        """Persist and send a notification to the target report owner."""
        record = NotificationRecord(
            id=f"notif_{uuid4().hex[:12]}",
            item_id=payload.item_id,
            notification_type=payload.notification_type,
            title=payload.title[:118],
            message=payload.message[:395],
            related_match_id=payload.related_match_id,
        )
        for channel in self.channels:
            channel.send(record)

        entry = build_activity_entry(
            self.name,
            f"notified_{payload.notification_type.value}",
            f"sent notification '{record.title}' to report {payload.item_id}",
        )
        return NotificationOutput(notification=record, activity_entry=entry)
