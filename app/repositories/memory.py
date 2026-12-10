"""Thread-safe in-memory repositories for local development and offline tests."""

import threading
from collections.abc import Callable
from datetime import datetime

from app.models.claim import ClaimRecord
from app.models.enums import CampusLocation, ItemCategory, ReportType
from app.models.item import ItemRecord, ensure_utc
from app.models.match import MatchRecord
from app.models.notification import NotificationRecord
from app.repositories.base import (
    ClaimRepository,
    ItemRepository,
    MatchRepository,
    NotificationRepository,
)


class InMemoryItemRepository(ItemRepository):
    """In-memory implementation of ItemRepository."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: dict[str, ItemRecord] = {}

    def save(self, item: ItemRecord) -> ItemRecord:
        with self._lock:
            stored = item.model_copy(deep=True)
            self._items[stored.id] = stored
            return stored.model_copy(deep=True)

    def get(self, item_id: str) -> ItemRecord | None:
        with self._lock:
            item = self._items.get(item_id)
            return item.model_copy(deep=True) if item else None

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
        with self._lock:
            items = list(self._items.values())

        filtered: list[ItemRecord] = []
        from_utc = ensure_utc(date_from) if date_from else None
        to_utc = ensure_utc(date_to) if date_to else None

        for item in items:
            if report_type is not None and item.report_type != report_type:
                continue
            if category is not None and item.category != category:
                continue
            if location is not None and item.location != location:
                continue
            event_ts = ensure_utc(item.event_timestamp)
            if from_utc is not None and event_ts < from_utc:
                continue
            if to_utc is not None and event_ts > to_utc:
                continue
            filtered.append(item.model_copy(deep=True))

        filtered.sort(key=lambda rec: ensure_utc(rec.created_at), reverse=True)
        total = len(filtered)
        return filtered[offset : offset + limit], total

    def list_all_by_type(self, report_type: ReportType) -> list[ItemRecord]:
        with self._lock:
            return [
                item.model_copy(deep=True)
                for item in self._items.values()
                if item.report_type == report_type
            ]

    def find_by_pickup_code(self, pickup_code: str) -> list[ItemRecord]:
        normalized = pickup_code.strip().upper()
        with self._lock:
            return [
                item.model_copy(deep=True)
                for item in self._items.values()
                if item.pickup_plan is not None
                and item.pickup_plan.pickup_code.upper() == normalized
            ]

    def count_all(self) -> int:
        with self._lock:
            return len(self._items)


class InMemoryMatchRepository(MatchRepository):
    """In-memory implementation of MatchRepository."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._matches: dict[str, MatchRecord] = {}

    def save(self, match: MatchRecord) -> MatchRecord:
        with self._lock:
            stored = match.model_copy(deep=True)
            self._matches[stored.id] = stored
            return stored.model_copy(deep=True)

    def get(self, match_id: str) -> MatchRecord | None:
        with self._lock:
            match = self._matches.get(match_id)
            return match.model_copy(deep=True) if match else None

    def get_by_pair(self, lost_item_id: str, found_item_id: str) -> MatchRecord | None:
        with self._lock:
            for match in self._matches.values():
                if match.lost_item_id == lost_item_id and match.found_item_id == found_item_id:
                    return match.model_copy(deep=True)
            return None

    def list_for_item(self, item_id: str) -> list[MatchRecord]:
        with self._lock:
            results = [
                match.model_copy(deep=True)
                for match in self._matches.values()
                if match.lost_item_id == item_id or match.found_item_id == item_id
            ]
        results.sort(key=lambda m: m.score, reverse=True)
        return results

    def count_all(self) -> int:
        with self._lock:
            return len(self._matches)


class InMemoryClaimRepository(ClaimRepository):
    """In-memory implementation of ClaimRepository with lock-guarded atomic updates."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._claims: dict[str, ClaimRecord] = {}

    def save(self, claim: ClaimRecord) -> ClaimRecord:
        with self._lock:
            stored = claim.model_copy(deep=True)
            self._claims[stored.id] = stored
            return stored.model_copy(deep=True)

    def get(self, claim_id: str) -> ClaimRecord | None:
        with self._lock:
            claim = self._claims.get(claim_id)
            return claim.model_copy(deep=True) if claim else None

    def get_by_lost_and_match(self, lost_item_id: str, match_id: str) -> ClaimRecord | None:
        with self._lock:
            for claim in self._claims.values():
                if claim.lost_item_id == lost_item_id and claim.match_id == match_id:
                    return claim.model_copy(deep=True)
            return None

    def atomic_update(
        self,
        claim_id: str,
        updater: Callable[[ClaimRecord], ClaimRecord],
    ) -> ClaimRecord:
        with self._lock:
            existing = self._claims.get(claim_id)
            if existing is None:
                raise ValueError(f"Claim {claim_id} not found.")
            updated = updater(existing.model_copy(deep=True))
            stored = updated.model_copy(deep=True)
            self._claims[claim_id] = stored
            return stored.model_copy(deep=True)


class InMemoryNotificationRepository(NotificationRepository):
    """In-memory implementation of NotificationRepository."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._notifications: dict[str, NotificationRecord] = {}

    def save(self, notification: NotificationRecord) -> NotificationRecord:
        with self._lock:
            stored = notification.model_copy(deep=True)
            self._notifications[stored.id] = stored
            return stored.model_copy(deep=True)

    def list_for_item(self, item_id: str) -> list[NotificationRecord]:
        with self._lock:
            items = [
                notif.model_copy(deep=True)
                for notif in self._notifications.values()
                if notif.item_id == item_id
            ]
        items.sort(key=lambda n: ensure_utc(n.created_at), reverse=True)
        return items
