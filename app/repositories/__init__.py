"""Repository and storage abstractions with in-memory and Google Cloud backends."""

from app.repositories.base import (
    ClaimRepository,
    ItemRepository,
    MatchRepository,
    MediaStorage,
    NotificationRepository,
    RepositoryBundle,
)
from app.repositories.memory import (
    InMemoryClaimRepository,
    InMemoryItemRepository,
    InMemoryMatchRepository,
    InMemoryNotificationRepository,
)
from app.repositories.storage import GCSMediaStorage, InMemoryMediaStorage

__all__ = [
    "ClaimRepository",
    "GCSMediaStorage",
    "InMemoryClaimRepository",
    "InMemoryItemRepository",
    "InMemoryMatchRepository",
    "InMemoryMediaStorage",
    "InMemoryNotificationRepository",
    "ItemRepository",
    "MatchRepository",
    "MediaStorage",
    "NotificationRepository",
    "RepositoryBundle",
]
