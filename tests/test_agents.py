"""Tests for multi-agent workflows, ID redaction, verification attempt limits, and seeding."""

from datetime import UTC, datetime, timedelta
from io import BytesIO

from PIL import Image

from app.agents.orchestrator import AgentOrchestrator, StaffPasscodeError
from app.config import Settings
from app.models import (
    CampusLocation,
    ClaimStatus,
    ItemCategory,
    ItemCreate,
    ItemStatus,
    ReportType,
)
from app.repositories import (
    InMemoryClaimRepository,
    InMemoryItemRepository,
    InMemoryMatchRepository,
    InMemoryMediaStorage,
    InMemoryNotificationRepository,
    RepositoryBundle,
)
from app.services.gemini_client import GeminiService
from app.services.seed import seed_demo_data


def _build_orchestrator(
    gemini_client: object | None = None,
) -> tuple[AgentOrchestrator, RepositoryBundle]:
    settings = Settings(
        gemini_api_key="",
        use_vertex_ai=False,
        staff_passcode="campus-desk-999",
    )
    repos = RepositoryBundle(
        items=InMemoryItemRepository(),
        matches=InMemoryMatchRepository(),
        claims=InMemoryClaimRepository(),
        notifications=InMemoryNotificationRepository(),
        media=InMemoryMediaStorage(),
    )
    gemini = GeminiService(settings=settings, client=gemini_client)
    return AgentOrchestrator(repos=repos, gemini=gemini, settings=settings), repos


def _make_jpeg() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (120, 80), color=(20, 40, 120)).save(buf, format="JPEG")
    return buf.getvalue()


def test_intake_redacts_id_card_photo_and_computes_embedding() -> None:
    """ID Card uploads store a blurred public thumbnail and clean private original."""
    orch, repos = _build_orchestrator()
    payload = ItemCreate(
        report_type=ReportType.FOUND,
        category=ItemCategory.ID_CARD,
        description="Found student ID card near Main Gate. Name on card is CS department.",
        event_timestamp=datetime.now(UTC) - timedelta(hours=1),
        location=CampusLocation.MAIN_GATE,
        contact_name="Guard",
        contact_email="guard@campus.edu",
    )
    item, token = orch.submit_report(payload, raw_image_bytes=_make_jpeg())
    assert token
    assert item.is_id_redacted is True
    assert item.public_image_key is not None
    assert item.original_image_key is not None
    assert len(item.embedding) > 0
    pub_bytes = repos.media.get_bytes(item.public_image_key)
    orig_bytes = repos.media.get_bytes(item.original_image_key)
    assert pub_bytes is not None and orig_bytes is not None
    assert pub_bytes != orig_bytes


def test_verification_attempt_limit_locks_after_three_failures() -> None:
    """Three failed verification attempts lock the claim for manual security desk review."""
    orch, repos = _build_orchestrator()
    now = datetime.now(UTC)
    lost, _ = orch.submit_report(
        ItemCreate(
            report_type=ReportType.LOST,
            category=ItemCategory.WALLET_PURSE,
            description="Lost brown leather Fossil wallet near Library.",
            event_timestamp=now - timedelta(hours=4),
            location=CampusLocation.LIBRARY,
            contact_name="Asha",
            contact_email="asha@campus.edu",
        )
    )
    found, _ = orch.submit_report(
        ItemCreate(
            report_type=ReportType.FOUND,
            category=ItemCategory.WALLET_PURSE,
            description=(
                "Found brown leather Fossil wallet near Library. "
                "Inside there is a metro pass and sticker."
            ),
            event_timestamp=now - timedelta(hours=2),
            location=CampusLocation.LIBRARY,
            contact_name="Ravi",
            contact_email="ravi@campus.edu",
        ),
        raw_image_bytes=_make_jpeg(),
    )
    matches = orch.run_matching_for_item(lost.id)
    assert len(matches) >= 1
    match_id = matches[0].id

    claim = orch.start_claim(lost.id, match_id)
    assert len(claim.questions) == 3

    for idx in range(3):
        claim = orch.submit_verification_answers(
            lost.id,
            match_id,
            ["wrong answer alpha", "wrong answer beta", f"wrong answer gamma {idx}"],
        )

    assert claim.attempt_count == 3
    assert claim.status == ClaimStatus.LOCKED_MANUAL_REVIEW
    assert claim.manual_review_flagged is True

    # 4th submission stays locked and does not increment attempts beyond 3
    claim_after = orch.submit_verification_answers(
        lost.id,
        match_id,
        ["metro pass", "sticker", "wallet"],
    )
    assert claim_after.attempt_count == 3
    assert claim_after.status == ClaimStatus.LOCKED_MANUAL_REVIEW
    notifs = repos.notifications.list_for_item(lost.id)
    assert any(n.notification_type.value == "manual_review_required" for n in notifs)


def test_full_end_to_end_verification_pickup_and_return() -> None:
    """Successful answers verify ownership, schedule pickup with code, and allow return."""
    orch, repos = _build_orchestrator()
    now = datetime.now(UTC)
    lost, _ = orch.submit_report(
        ItemCreate(
            report_type=ReportType.LOST,
            category=ItemCategory.BOTTLES,
            description="Lost silver HydroFlask bottle near Sports Ground.",
            event_timestamp=now - timedelta(hours=5),
            location=CampusLocation.SPORTS_GROUND,
            contact_name="Riya",
            contact_email="riya@campus.edu",
        )
    )
    found, _ = orch.submit_report(
        ItemCreate(
            report_type=ReportType.FOUND,
            category=ItemCategory.BOTTLES,
            description=(
                "Found silver HydroFlask bottle at Sports Ground. "
                "Green mountain sticker inside cap and engraved initials RS."
            ),
            event_timestamp=now - timedelta(hours=2),
            location=CampusLocation.SPORTS_GROUND,
            contact_name="Vikram",
            contact_email="vikram@campus.edu",
        ),
        raw_image_bytes=_make_jpeg(),
    )
    matches = orch.run_matching_for_item(lost.id)
    assert matches
    match_id = matches[0].id
    orch.start_claim(lost.id, match_id)

    claim = orch.submit_verification_answers(
        lost.id,
        match_id,
        [
            "It has engraved initials RS inside",
            "There is a green mountain sticker",
            "HydroFlask cap with mountain sticker",
        ],
    )
    assert claim.status == ClaimStatus.VERIFIED

    lost_updated = repos.items.get(lost.id)
    found_updated = repos.items.get(found.id)
    assert lost_updated is not None and found_updated is not None
    assert lost_updated.status == ItemStatus.PICKUP_SCHEDULED
    assert found_updated.status == ItemStatus.PICKUP_SCHEDULED
    assert lost_updated.pickup_plan is not None
    assert found_updated.pickup_plan is not None
    assert lost_updated.pickup_plan.pickup_code == found_updated.pickup_plan.pickup_code

    returned = orch.confirm_return(lost.id)
    assert returned.status == ItemStatus.RETURNED
    found_after_return = repos.items.get(found.id)
    assert found_after_return is not None
    assert found_after_return.status == ItemStatus.RETURNED


def test_seed_demo_data_populates_matching_pairs() -> None:
    """Seeding creates 10 items and at least two matching pairs when DB is empty."""
    orch, repos = _build_orchestrator()
    count = seed_demo_data(repos.items, orch)
    assert count == 10
    assert repos.matches.count_all() >= 2
    # Idempotent when called again
    assert seed_demo_data(repos.items, orch) == 0


def test_sparse_private_details_route_straight_to_manual_review() -> None:
    """Found items with too few private details skip questions and flag manual review."""
    orch, _repos = _build_orchestrator()
    now = datetime.now(UTC)
    found, _ = orch.submit_report(
        ItemCreate(
            report_type=ReportType.FOUND,
            category=ItemCategory.KEYS,
            description="Found a plain key near Main Gate.",
            event_timestamp=now - timedelta(hours=1),
            location=CampusLocation.MAIN_GATE,
            contact_name="Guard",
            contact_email="guard@campus.edu",
        ),
        raw_image_bytes=_make_jpeg(),
    )
    lost, _ = orch.submit_report(
        ItemCreate(
            report_type=ReportType.LOST,
            category=ItemCategory.KEYS,
            description="Lost a plain key near Main Gate.",
            event_timestamp=now - timedelta(hours=2),
            location=CampusLocation.MAIN_GATE,
            contact_name="Student",
            contact_email="student@campus.edu",
        ),
        run_matching=True,
    )
    matches = orch.repos.matches.list_for_item(lost.id)
    assert any(m.found_item_id == found.id for m in matches)
    match = next(m for m in matches if m.found_item_id == found.id)
    claim = orch.start_claim(lost.id, match.id)
    assert claim.questions == []
    assert claim.status == ClaimStatus.LOCKED_MANUAL_REVIEW
    assert claim.manual_review_flagged is True


def test_ai_failure_fallback_never_auto_approves_claim() -> None:
    """If Gemini evaluation fails at runtime, the claim routes to manual review."""
    from types import SimpleNamespace

    class _FailingModels:
        def generate_content(self, **kwargs):
            raise RuntimeError("Simulated Vertex AI outage")

        def embed_content(self, **kwargs):
            raise RuntimeError("Simulated embedding outage")

    orch, _repos = _build_orchestrator(gemini_client=SimpleNamespace(models=_FailingModels()))
    now = datetime.now(UTC)
    found, _ = orch.submit_report(
        ItemCreate(
            report_type=ReportType.FOUND,
            category=ItemCategory.WALLET_PURSE,
            description=(
                "Found brown leather Fossil wallet at Library. "
                "Inside has metro pass and yellow sticker."
            ),
            event_timestamp=now - timedelta(hours=1),
            location=CampusLocation.LIBRARY,
            contact_name="Finder",
            contact_email="finder@campus.edu",
        ),
        raw_image_bytes=_make_jpeg(),
    )
    lost, _ = orch.submit_report(
        ItemCreate(
            report_type=ReportType.LOST,
            category=ItemCategory.WALLET_PURSE,
            description="Lost brown leather Fossil wallet at Library.",
            event_timestamp=now - timedelta(hours=3),
            location=CampusLocation.LIBRARY,
            contact_name="Owner",
            contact_email="owner@campus.edu",
        ),
        run_matching=True,
    )
    match = next(
        m for m in orch.repos.matches.list_for_item(lost.id) if m.found_item_id == found.id
    )
    orch.start_claim(lost.id, match.id)
    claim = orch.submit_verification_answers(
        lost.id,
        match.id,
        ["metro pass", "yellow sticker", "brown wallet"],
    )
    assert claim.status == ClaimStatus.LOCKED_MANUAL_REVIEW
    assert claim.manual_review_flagged is True


def test_security_desk_passcode_and_pickup_code_return() -> None:
    """Security Desk verifies staff passcode and pickup code before marking item returned."""
    import pytest

    orch, repos = _build_orchestrator()
    lost, _tok, _match, claim = orch.create_demo_journey()
    verified = orch.submit_verification_answers(
        lost.id,
        claim.match_id,
        claim.demo_expected_answers,
    )
    assert verified.status == ClaimStatus.VERIFIED
    refreshed = repos.items.get(lost.id)
    assert refreshed is not None and refreshed.pickup_plan is not None
    code = refreshed.pickup_plan.pickup_code

    with pytest.raises(StaffPasscodeError):
        orch.confirm_return_by_pickup_code(code, "wrong-passcode")

    returned_items = orch.confirm_return_by_pickup_code(code, "campus-desk-999")
    assert len(returned_items) >= 1
    assert all(item.status == ItemStatus.RETURNED for item in returned_items)
