"""Realistic text-only campus seed dataset for startup initialization."""

from datetime import UTC, datetime, timedelta

from app.models.enums import CampusLocation, ItemCategory, ReportType
from app.models.item import ItemCreate

_SEED_SPECS: tuple[tuple[ReportType, ItemCategory, str, int, CampusLocation, str, str], ...] = (
    (
        ReportType.LOST,
        ItemCategory.WALLET_PURSE,
        "Lost my brown leather Fossil bi-fold wallet near the Library reading room. "
        "It has a slight scuff on the front corner.",
        8,
        CampusLocation.LIBRARY,
        "Aarav Sharma",
        "aarav.sharma@campus.edu",
    ),
    (
        ReportType.FOUND,
        ItemCategory.WALLET_PURSE,
        "Found a brown leather Fossil bi-fold wallet on a desk outside the Library. "
        "Inside there is a blue metro card and initials AS engraved inside the flap.",
        5,
        CampusLocation.ADMIN_BLOCK,
        "Priya Nair",
        "priya.nair@campus.edu",
    ),
    (
        ReportType.LOST,
        ItemCategory.ELECTRONICS,
        "Misplaced black Sony wireless earbuds in their charging case after lab class "
        "at the Computer Lab.",
        14,
        CampusLocation.COMPUTER_LAB,
        "Kabir Mehta",
        "kabir.mehta@campus.edu",
    ),
    (
        ReportType.FOUND,
        ItemCategory.ELECTRONICS,
        "Found black Sony wireless earbuds charging case near the Canteen. "
        "There is a small yellow star sticker inside the lid.",
        11,
        CampusLocation.CANTEEN,
        "Neha Verma",
        "neha.verma@campus.edu",
    ),
    (
        ReportType.LOST,
        ItemCategory.BOTTLES,
        "Left a silver stainless steel HydroFlask water bottle on the bleachers at Sports Ground.",
        28,
        CampusLocation.SPORTS_GROUND,
        "Riya Sen",
        "riya.sen@campus.edu",
    ),
    (
        ReportType.FOUND,
        ItemCategory.BOTTLES,
        "Found a silver stainless steel HydroFlask bottle at the Sports Ground pavilion. "
        "It has a green mountain sticker near the base and a small dent.",
        26,
        CampusLocation.SPORTS_GROUND,
        "Vikram Joshi",
        "vikram.joshi@campus.edu",
    ),
    (
        ReportType.FOUND,
        ItemCategory.ID_CARD,
        "Found a university student ID card on a blue lanyard near Main Gate. "
        "Name printed on card belongs to Computer Science department.",
        18,
        CampusLocation.MAIN_GATE,
        "Campus Guard",
        "security@campus.edu",
    ),
    (
        ReportType.FOUND,
        ItemCategory.KEYS,
        "Found a silver keychain with three hostel keys and a red plastic tag "
        "outside Hostel Block A.",
        48,
        CampusLocation.HOSTEL_BLOCK_A,
        "Hostel Warden",
        "warden.a@campus.edu",
    ),
    (
        ReportType.FOUND,
        ItemCategory.BOOKS_NOTES,
        "Found a spiral-bound Algorithms notebook with blue fabric cover in Auditorium. "
        "Inside cover has handwritten lecture schedule and sticky notes.",
        33,
        CampusLocation.AUDITORIUM,
        "Ananya Iyer",
        "ananya.iyer@campus.edu",
    ),
    (
        ReportType.LOST,
        ItemCategory.ACCESSORIES,
        "Lost black Ray-Ban reading glasses in a hard grey case near Parking Area.",
        53,
        CampusLocation.PARKING_AREA,
        "Dev Kapoor",
        "dev.kapoor@campus.edu",
    ),
)


def build_seed_reports() -> list[ItemCreate]:
    """Build 10 realistic campus reports including matching pairs; returns list[ItemCreate]."""
    now = datetime.now(UTC)
    return [
        ItemCreate(
            report_type=rtype,
            category=cat,
            description=desc,
            event_timestamp=now - timedelta(hours=hours_ago),
            location=loc,
            contact_name=name,
            contact_email=email,
        )
        for rtype, cat, desc, hours_ago, loc, name, email in _SEED_SPECS
    ]
