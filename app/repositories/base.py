"""Abstract repository interfaces for items, matches, claims, notifications, and media."""

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from app.models.claim import ClaimRecord
from app.models.enums import CampusLocation, ItemCategory, ReportType
from app.models.item import ItemRecord
from app.models.match import MatchRecord
from app.models.notification import NotificationRecord


class ItemRepository(ABC):
    """Persistence contract for lost and found item reports."""

    @abstractmethod
    def save(self, item: ItemRecord) -> ItemRecord:
        """Create or update an item record."""

    @abstractmethod
    def get(self, item_id: str) -> ItemRecord | None:
        """Fetch an item by ID."""

    @abstractmethod
    def list_items(
        self,
        *,
        report_type: ReportType | None = None,
        category: ItemCategory | None = None,
        location: CampusLocation | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[list[ItemRecord], int]:
        """List filtered items with pagination; returns (items, total_count)."""

    @abstractmethod
    def list_all_by_type(self, report_type: ReportType) -> list[ItemRecord]:
        """Return all items of the specified report type for matching pre-filtering."""

    @abstractmethod
    def find_by_pickup_code(self, pickup_code: str) -> list[ItemRecord]:
        """Return items whose pickup plan matches the given one-time pickup code."""

    @abstractmethod
    def count_all(self) -> int:
        """Return total number of stored reports."""


class MatchRepository(ABC):
    """Persistence contract for ranked item matches."""

    @abstractmethod
    def save(self, match: MatchRecord) -> MatchRecord:
        """Create or update a match record."""

    @abstractmethod
    def get(self, match_id: str) -> MatchRecord | None:
        """Fetch a match by ID."""

    @abstractmethod
    def get_by_pair(self, lost_item_id: str, found_item_id: str) -> MatchRecord | None:
        """Fetch an existing match between a specific lost and found pair."""

    @abstractmethod
    def list_for_item(self, item_id: str) -> list[MatchRecord]:
        """Return matches referencing item_id sorted by descending score."""

    @abstractmethod
    def count_all(self) -> int:
        """Return total number of stored matches."""


class ClaimRepository(ABC):
    """Persistence contract for ownership verification claims."""

    @abstractmethod
    def save(self, claim: ClaimRecord) -> ClaimRecord:
        """Create or update a claim record."""

    @abstractmethod
    def get(self, claim_id: str) -> ClaimRecord | None:
        """Fetch a claim by ID."""

    @abstractmethod
    def get_by_lost_and_match(self, lost_item_id: str, match_id: str) -> ClaimRecord | None:
        """Fetch the claim for a lost item and match pair."""

    @abstractmethod
    def atomic_update(
        self,
        claim_id: str,
        updater: Callable[[ClaimRecord], ClaimRecord],
    ) -> ClaimRecord:
        """Atomically read, transform, and persist a claim record."""


class NotificationRepository(ABC):
    """Persistence contract for per-report notifications."""

    @abstractmethod
    def save(self, notification: NotificationRecord) -> NotificationRecord:
        """Store a notification."""

    @abstractmethod
    def list_for_item(self, item_id: str) -> list[NotificationRecord]:
        """List notifications belonging to an item newest-first."""


class MediaStorage(ABC):
    """Storage contract for public/blurred and private original item images."""

    @abstractmethod
    def put_bytes(self, key: str, data: bytes, content_type: str = "image/jpeg") -> str:
        """Store image bytes under key and return the stored key."""

    @abstractmethod
    def get_bytes(self, key: str) -> bytes | None:
        """Read image bytes for key, or None if missing."""

    @abstractmethod
    def get_signed_url(self, key: str, ttl_seconds: int = 300) -> str | None:
        """Return a short-lived signed URL if supported by backend, else None."""


@dataclass
class RepositoryBundle:
    """Grouped repositories and media storage injected into agents and API routes."""

    items: ItemRepository
    matches: MatchRepository
    claims: ClaimRepository
    notifications: NotificationRepository
    media: MediaStorage
