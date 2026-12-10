"""Tests for Pydantic v2 input validation and centralized configuration."""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.config import (
    CAMPUS_LOCATIONS,
    MATCH_WEIGHTS,
    get_settings,
)
from app.models import CampusLocation, ItemCategory, ItemCreate, ReportType


def test_campus_locations_all_configured() -> None:
    """Every CampusLocation enum member has coordinates and staffing metadata."""
    for location in CampusLocation:
        assert location in CAMPUS_LOCATIONS
        place = CAMPUS_LOCATIONS[location]
        assert -90.0 <= place.latitude <= 90.0
        assert -180.0 <= place.longitude <= 180.0
        assert place.desk_label


def test_match_weights_sum_to_one() -> None:
    """Configured matching score weights sum to 1.0."""
    assert pytest.approx(sum(MATCH_WEIGHTS.values()), rel=1e-6) == 1.0


def test_item_create_valid_payload() -> None:
    """Valid report payload is accepted and normalized to UTC."""
    now = datetime.now(UTC) - timedelta(hours=1)
    item = ItemCreate(
        report_type=ReportType.LOST,
        category=ItemCategory.WALLET_PURSE,
        description="  Brown   leather wallet lost near the library entrance  ",
        event_timestamp=now,
        location=CampusLocation.LIBRARY,
        contact_name="  Asha Rao  ",
        contact_email="asha.rao@campus.edu",
    )
    assert item.description == "Brown leather wallet lost near the library entrance"
    assert item.contact_name == "Asha Rao"
    assert item.event_timestamp.tzinfo is not None


def test_item_create_rejects_future_timestamp() -> None:
    """Timestamps more than 5 minutes in the future are rejected."""
    future_time = datetime.now(UTC) + timedelta(hours=2)
    with pytest.raises(ValidationError, match="future"):
        ItemCreate(
            report_type=ReportType.FOUND,
            category=ItemCategory.KEYS,
            description="Silver keychain with two keys found outside main gate",
            event_timestamp=future_time,
            location=CampusLocation.MAIN_GATE,
            contact_name="Rohan Patel",
            contact_email="rohan@campus.edu",
        )


def test_item_create_rejects_short_description_and_bad_email() -> None:
    """Short descriptions, bad emails, and invalid enums fail validation."""
    with pytest.raises(ValidationError):
        ItemCreate(
            report_type=ReportType.LOST,
            category=ItemCategory.BAGS,
            description="too short",
            event_timestamp=datetime.now(UTC) - timedelta(minutes=10),
            location=CampusLocation.CANTEEN,
            contact_name="Meera",
            contact_email="not-an-email",
        )


def test_settings_defaults() -> None:
    """Settings load cleanly with safe defaults and no required cloud credentials."""
    settings = get_settings()
    assert settings.gemini_model
    assert settings.embedding_model
    assert settings.port == 8080
