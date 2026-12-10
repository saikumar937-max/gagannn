"""Google Cloud Firestore repository implementations."""

from collections.abc import Callable
from datetime import datetime
from typing import Any

from google.cloud import firestore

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


class FirestoreItemRepository(ItemRepository):
    """Firestore-backed repository for lost and found reports."""

    COLLECTION = "items"

    def __init__(self, client: firestore.Client) -> None:
        self.collection = client.collection(self.COLLECTION)

    def save(self, item: ItemRecord) -> ItemRecord:
        data = item.model_dump(mode="json")
        self.collection.document(item.id).set(data)
        return item

    def get(self, item_id: str) -> ItemRecord | None:
        snapshot = self.collection.document(item_id).get()
        if not snapshot.exists:
            return None
        return ItemRecord.model_validate(snapshot.to_dict())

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
        query: Any = self.collection
        if report_type is not None:
            query = query.where("report_type", "==", report_type.value)
        if category is not None:
            query = query.where("category", "==", category.value)
        if location is not None:
            query = query.where("location", "==", location.value)

        records = [ItemRecord.model_validate(doc.to_dict()) for doc in query.stream()]
        from_utc = ensure_utc(date_from) if date_from else None
        to_utc = ensure_utc(date_to) if date_to else None

        filtered: list[ItemRecord] = []
        for rec in records:
            event_ts = ensure_utc(rec.event_timestamp)
            if from_utc is not None and event_ts < from_utc:
                continue
            if to_utc is not None and event_ts > to_utc:
                continue
            filtered.append(rec)

        filtered.sort(key=lambda r: ensure_utc(r.created_at), reverse=True)
        return filtered[offset : offset + limit], len(filtered)

    def list_all_by_type(self, report_type: ReportType) -> list[ItemRecord]:
        query = self.collection.where("report_type", "==", report_type.value)
        return [ItemRecord.model_validate(doc.to_dict()) for doc in query.stream()]

    def find_by_pickup_code(self, pickup_code: str) -> list[ItemRecord]:
        normalized = pickup_code.strip().upper()
        docs = self.collection.where("pickup_plan.pickup_code", "==", normalized).stream()
        return [ItemRecord.model_validate(doc.to_dict()) for doc in docs]

    def count_all(self) -> int:
        return sum(1 for _ in self.collection.select([]).stream())


class FirestoreMatchRepository(MatchRepository):
    """Firestore-backed repository for ranked item matches."""

    COLLECTION = "matches"

    def __init__(self, client: firestore.Client) -> None:
        self.collection = client.collection(self.COLLECTION)

    def save(self, match: MatchRecord) -> MatchRecord:
        self.collection.document(match.id).set(match.model_dump(mode="json"))
        return match

    def get(self, match_id: str) -> MatchRecord | None:
        snapshot = self.collection.document(match_id).get()
        if not snapshot.exists:
            return None
        return MatchRecord.model_validate(snapshot.to_dict())

    def get_by_pair(self, lost_item_id: str, found_item_id: str) -> MatchRecord | None:
        docs = (
            self.collection.where("lost_item_id", "==", lost_item_id)
            .where("found_item_id", "==", found_item_id)
            .limit(1)
            .stream()
        )
        for doc in docs:
            return MatchRecord.model_validate(doc.to_dict())
        return None

    def list_for_item(self, item_id: str) -> list[MatchRecord]:
        lost_docs = self.collection.where("lost_item_id", "==", item_id).stream()
        found_docs = self.collection.where("found_item_id", "==", item_id).stream()
        by_id: dict[str, MatchRecord] = {}
        for doc in (*lost_docs, *found_docs):
            record = MatchRecord.model_validate(doc.to_dict())
            by_id[record.id] = record
        results = list(by_id.values())
        results.sort(key=lambda m: m.score, reverse=True)
        return results

    def count_all(self) -> int:
        return sum(1 for _ in self.collection.select([]).stream())


class FirestoreClaimRepository(ClaimRepository):
    """Firestore-backed repository for verification claims with transactional updates."""

    COLLECTION = "claims"

    def __init__(self, client: firestore.Client) -> None:
        self.client = client
        self.collection = client.collection(self.COLLECTION)

    def save(self, claim: ClaimRecord) -> ClaimRecord:
        self.collection.document(claim.id).set(claim.model_dump(mode="json"))
        return claim

    def get(self, claim_id: str) -> ClaimRecord | None:
        snapshot = self.collection.document(claim_id).get()
        if not snapshot.exists:
            return None
        return ClaimRecord.model_validate(snapshot.to_dict())

    def get_by_lost_and_match(self, lost_item_id: str, match_id: str) -> ClaimRecord | None:
        docs = (
            self.collection.where("lost_item_id", "==", lost_item_id)
            .where("match_id", "==", match_id)
            .limit(1)
            .stream()
        )
        for doc in docs:
            return ClaimRecord.model_validate(doc.to_dict())
        return None

    def atomic_update(
        self,
        claim_id: str,
        updater: Callable[[ClaimRecord], ClaimRecord],
    ) -> ClaimRecord:
        doc_ref = self.collection.document(claim_id)
        transaction = self.client.transaction()

        @firestore.transactional
        def _run_in_tx(tx: Any) -> ClaimRecord:
            snapshot = doc_ref.get(transaction=tx)
            if not snapshot.exists:
                raise ValueError(f"Claim {claim_id} not found.")
            current = ClaimRecord.model_validate(snapshot.to_dict())
            updated = updater(current)
            tx.set(doc_ref, updated.model_dump(mode="json"))
            return updated

        result: ClaimRecord = _run_in_tx(transaction)
        return result


class FirestoreNotificationRepository(NotificationRepository):
    """Firestore-backed repository for owner notifications."""

    COLLECTION = "notifications"

    def __init__(self, client: firestore.Client) -> None:
        self.collection = client.collection(self.COLLECTION)

    def save(self, notification: NotificationRecord) -> NotificationRecord:
        self.collection.document(notification.id).set(notification.model_dump(mode="json"))
        return notification

    def list_for_item(self, item_id: str) -> list[NotificationRecord]:
        docs = self.collection.where("item_id", "==", item_id).stream()
        items = [NotificationRecord.model_validate(doc.to_dict()) for doc in docs]
        items.sort(key=lambda n: ensure_utc(n.created_at), reverse=True)
        return items
