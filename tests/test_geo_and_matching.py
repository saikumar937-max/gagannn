"""Unit tests for haversine distance, pre-filtering, and pure match scoring."""

from datetime import UTC, datetime, timedelta

from app.agents.matching import (
    build_match_explanation,
    cosine_similarity,
    passes_prefilter,
    score_candidate,
)
from app.models import (
    CampusLocation,
    ExtractedAttributes,
    ItemCategory,
    ItemRecord,
    ItemStatus,
    ReportType,
)
from app.services.geo import haversine_meters, location_distance_meters, nearest_staffed_location


def _make_item(
    *,
    item_id: str,
    report_type: ReportType,
    category: ItemCategory = ItemCategory.WALLET_PURSE,
    location: CampusLocation = CampusLocation.LIBRARY,
    hours_offset: float = 0.0,
    brand: str = "Fossil",
    colours: list[str] | None = None,
    embedding: list[float] | None = None,
    status: ItemStatus = ItemStatus.REPORTED,
) -> ItemRecord:
    base_time = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    return ItemRecord(
        id=item_id,
        report_type=report_type,
        category=category,
        raw_description="Brown Fossil leather wallet",
        event_timestamp=base_time + timedelta(hours=hours_offset),
        location=location,
        contact_name="Test User",
        contact_email="test@campus.edu",
        token_hash="hash",
        status=status,
        public_attributes=ExtractedAttributes(
            category=category,
            sub_type="wallet",
            colours=colours if colours is not None else ["brown"],
            brand=brand,
            material="leather",
            distinguishing_marks=["scuff"],
            normalized_description="Wallet: brown leather Fossil wallet",
        ),
        embedding=embedding if embedding is not None else [0.8, 0.6, 0.0],
    )


def test_haversine_distance_sanity() -> None:
    """Haversine returns zero for identical coordinates and positive meters otherwise."""
    assert haversine_meters(12.9716, 77.5946, 12.9716, 77.5946) == 0.0
    dist = location_distance_meters(CampusLocation.LIBRARY, CampusLocation.ADMIN_BLOCK)
    assert 20.0 < dist < 500.0


def test_nearest_staffed_location_picks_staffed_desk() -> None:
    """Unstaffed locations resolve to the closest staffed campus desk."""
    place = nearest_staffed_location(CampusLocation.CANTEEN)
    assert place.is_staffed_pickup is True


def test_prefilter_rejects_same_type_incompatible_and_bad_time() -> None:
    """Pre-filter enforces opposite type, category compatibility, and 14-day post-loss window."""
    lost = _make_item(item_id="l1", report_type=ReportType.LOST, hours_offset=0.0)
    same_type = _make_item(item_id="l2", report_type=ReportType.LOST, hours_offset=2.0)
    wrong_cat = _make_item(
        item_id="f1",
        report_type=ReportType.FOUND,
        category=ItemCategory.BOTTLES,
        hours_offset=2.0,
    )
    found_before_lost = _make_item(item_id="f2", report_type=ReportType.FOUND, hours_offset=-1.0)
    found_too_late = _make_item(
        item_id="f3",
        report_type=ReportType.FOUND,
        hours_offset=24.0 * 15,
    )
    valid_found = _make_item(item_id="f4", report_type=ReportType.FOUND, hours_offset=3.0)

    assert passes_prefilter(lost, same_type) is False
    assert passes_prefilter(lost, wrong_cat) is False
    assert passes_prefilter(lost, found_before_lost) is False
    assert passes_prefilter(lost, found_too_late) is False
    assert passes_prefilter(lost, valid_found) is True


def test_prefilter_allows_small_lost_time_estimate_tolerance() -> None:
    """Pre-filter allows a small tolerance (within 30 min) for estimated lost timestamps."""
    lost = _make_item(item_id="l_tol", report_type=ReportType.LOST, hours_offset=0.0)
    slightly_before = _make_item(
        item_id="f_tol",
        report_type=ReportType.FOUND,
        hours_offset=-0.25,
    )
    assert passes_prefilter(lost, slightly_before) is True


def test_cosine_similarity_bounds() -> None:
    """Cosine similarity returns 1.0 for identical vectors and 0.0 for orthogonal."""
    assert cosine_similarity([1.0, 0.0], [1.0, 0.0]) == 1.0
    assert cosine_similarity([1.0, 0.0], [0.0, 1.0]) == 0.0
    assert cosine_similarity([], []) == 0.0


def test_score_candidate_ranks_close_matching_pair_higher() -> None:
    """Identical brand/colour/nearby/recent candidate scores much higher than weak candidate."""
    lost = _make_item(item_id="l1", report_type=ReportType.LOST, hours_offset=0.0)
    strong_found = _make_item(
        item_id="f_strong",
        report_type=ReportType.FOUND,
        location=CampusLocation.ADMIN_BLOCK,
        hours_offset=2.0,
        embedding=[0.8, 0.6, 0.0],
    )
    weak_found = _make_item(
        item_id="f_weak",
        report_type=ReportType.FOUND,
        location=CampusLocation.HOSTEL_BLOCK_B,
        hours_offset=240.0,
        brand="OtherBrand",
        colours=["red"],
        embedding=[0.0, 0.0, 1.0],
    )

    strong_score = score_candidate(lost, strong_found)
    weak_score = score_candidate(lost, weak_found)
    assert strong_score.total_score > 0.85
    assert strong_score.total_score > weak_score.total_score

    explanation = build_match_explanation(lost, strong_found, strong_score)
    assert "Fossil" in explanation
    assert "brown" in explanation
