"""Domain enumerations for items, locations, claims, and notifications."""

from enum import StrEnum


class ReportType(StrEnum):
    """Whether the report describes a lost or found belonging."""

    LOST = "lost"
    FOUND = "found"


class ItemCategory(StrEnum):
    """Supported campus item categories."""

    ID_CARD = "ID Card"
    ELECTRONICS = "Electronics"
    WALLET_PURSE = "Wallet / Purse"
    BOOKS_NOTES = "Books & Notes"
    BAGS = "Bags"
    KEYS = "Keys"
    BOTTLES = "Bottles"
    ACCESSORIES = "Accessories"
    OTHER = "Other"


class CampusLocation(StrEnum):
    """Fixed campus locations with known coordinates."""

    MAIN_GATE = "Main Gate"
    LIBRARY = "Library"
    CANTEEN = "Canteen"
    AUDITORIUM = "Auditorium"
    ADMIN_BLOCK = "Admin Block"
    COMPUTER_LAB = "Computer Lab"
    SPORTS_GROUND = "Sports Ground"
    HOSTEL_BLOCK_A = "Hostel Block A"
    HOSTEL_BLOCK_B = "Hostel Block B"
    PARKING_AREA = "Parking Area"
    SECURITY_DESK = "Security Desk"


class ItemStatus(StrEnum):
    """Lifecycle states managed by the Recovery Coordinator Agent."""

    REPORTED = "reported"
    MATCHED = "matched"
    CLAIMED = "claimed"
    VERIFIED = "verified"
    PICKUP_SCHEDULED = "pickup_scheduled"
    RETURNED = "returned"
    CLOSED = "closed"
    EXPIRED = "expired"


class ClaimStatus(StrEnum):
    """Lifecycle states for an ownership verification claim."""

    PENDING_QUESTIONS = "pending_questions"
    AWAITING_ANSWERS = "awaiting_answers"
    VERIFIED = "verified"
    REJECTED = "rejected"
    LOCKED_MANUAL_REVIEW = "locked_manual_review"


class NotificationType(StrEnum):
    """Types of in-app notifications sent to report owners."""

    POSSIBLE_MATCH = "possible_match"
    QUESTIONS_WAITING = "questions_waiting"
    VERIFIED = "verified"
    PICKUP_ARRANGED = "pickup_arranged"
    RETURNED = "returned"
    MANUAL_REVIEW_REQUIRED = "manual_review_required"
