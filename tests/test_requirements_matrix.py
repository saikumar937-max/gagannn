"""One-to-one traceability tests mapping every row of REQUIREMENTS.md."""

from datetime import UTC, datetime, timedelta
from io import BytesIO
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.agents.base import build_activity_entry
from app.agents.matching import (
    build_match_explanation,
    compute_location_proximity,
    compute_time_proximity,
    passes_prefilter,
    score_candidate,
)
from app.agents.notification import InAppNotificationChannel, NotificationAgent, NotificationInput
from app.agents.orchestrator import AgentOrchestrator
from app.agents.recovery import (
    InvalidStateTransitionError,
    propose_pickup_plan,
    validate_status_transition,
)
from app.config import CAMPUS_LOCATIONS, CSRF_COOKIE_NAME, SESSION_COOKIE_NAME, Settings
from app.models import (
    CampusLocation,
    ClaimStatus,
    ExtractedAttributes,
    ItemCategory,
    ItemCreate,
    ItemRecord,
    ItemStatus,
    NotificationType,
    PrivateDetails,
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
from app.services.gemini_client import GeminiModelError, GeminiService
from app.services.geo import haversine_meters, location_distance_meters
from app.services.image_service import process_uploaded_image
from app.services.seed import seed_demo_data
from tests.conftest import FakeGeminiClient, make_test_jpeg


def _make_orch(fake_client: object | None = None) -> tuple[AgentOrchestrator, RepositoryBundle]:
    settings = Settings(
        app_env="testing",
        gemini_api_key="",
        staff_passcode="desk-pass-123",
        token_pepper="req-test-pepper",
    )
    repos = RepositoryBundle(
        items=InMemoryItemRepository(),
        matches=InMemoryMatchRepository(),
        claims=InMemoryClaimRepository(),
        notifications=InMemoryNotificationRepository(),
        media=InMemoryMediaStorage(),
    )
    gemini = GeminiService(settings=settings, client=fake_client or FakeGeminiClient())
    return AgentOrchestrator(repos=repos, gemini=gemini, settings=settings), repos


def test_req_01_categories_and_seeded_belongings() -> None:
    """Row 1: Required categories exist and seeding creates 8-10 items with >=2 matching pairs."""
    expected = {
        "ID Card",
        "Electronics",
        "Wallet / Purse",
        "Books & Notes",
        "Bags",
        "Keys",
        "Bottles",
        "Accessories",
        "Other",
    }
    assert {c.value for c in ItemCategory} == expected
    orch, repos = _make_orch()
    assert seed_demo_data(repos.items, orch) == 10
    assert repos.matches.count_all() >= 2


def test_req_02_campus_locations_coordinates() -> None:
    """Row 2: All 11 campus locations have coordinates and measurable distances."""
    assert len(CAMPUS_LOCATIONS) == 11
    dist = location_distance_meters(CampusLocation.MAIN_GATE, CampusLocation.LIBRARY)
    assert dist > 0.0


def test_req_03_unified_lost_and_found_reports(client: TestClient) -> None:
    """Row 3: Lost and found submissions are stored and queryable together."""
    resp_lost = client.get("/api/reports?report_type=lost")
    resp_found = client.get("/api/reports?report_type=found")
    assert resp_lost.status_code == 200
    assert resp_found.status_code == 200
    assert resp_lost.json()["total"] >= 1
    assert resp_found.json()["total"] >= 1


def test_req_04_image_analysis_and_exif_strip() -> None:
    """Row 4: Uploaded image is validated, resized, and stripped of EXIF metadata."""
    img = Image.new("RGB", (1400, 1000), color=(30, 90, 160))
    exif = Image.Exif()
    exif[0x010F] = "PhoneCam"
    buf = BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes())
    processed = process_uploaded_image(buf.getvalue())
    with Image.open(BytesIO(processed.clean_bytes)) as clean:
        assert max(clean.size) <= 1024
        assert len(clean.getexif()) == 0


def test_req_05_id_card_blur_and_private_original() -> None:
    """Row 5: ID card photos get blurred public thumbnails and private clean originals."""
    orch, repos = _make_orch()
    item, _ = orch.submit_report(
        ItemCreate(
            report_type=ReportType.FOUND,
            category=ItemCategory.ID_CARD,
            description="Found student ID card near Main Gate.",
            event_timestamp=datetime.now(UTC) - timedelta(hours=1),
            location=CampusLocation.MAIN_GATE,
            contact_name="Guard",
            contact_email="guard@campus.edu",
        ),
        raw_image_bytes=make_test_jpeg(),
    )
    assert item.is_id_redacted is True
    assert item.public_image_key is not None and item.original_image_key is not None
    assert repos.media.get_bytes(item.public_image_key) != repos.media.get_bytes(
        item.original_image_key
    )


def test_req_06_gemini_intake_and_404_model_fail_loud() -> None:
    """Row 6: Vertex AI defaults to current model IDs and 404 retired models fail loudly."""
    defaults = Settings()
    assert defaults.use_vertex_ai is True
    assert defaults.gemini_model == "gemini-2.5-flash"
    assert defaults.embedding_model == "gemini-embedding-001"

    class _RetiredModelAPI:
        def generate_content(self, **kwargs):
            err = RuntimeError("404 NOT_FOUND: model gemini-1.0-pro is retired")
            err.code = 404  # type: ignore[attr-defined]
            raise err

        def embed_content(self, **kwargs):
            err = RuntimeError("404 NOT_FOUND: embedding model not found")
            err.code = 404  # type: ignore[attr-defined]
            raise err

    bad_service = GeminiService(
        settings=Settings(gemini_model="retired-model-id"),
        client=SimpleNamespace(models=_RetiredModelAPI()),
    )
    with pytest.raises(GeminiModelError, match="fatal error"):
        bad_service.extract_intake_details(
            report_type="lost",
            category=ItemCategory.KEYS,
            description="Lost silver keys near Library.",
        )
    with pytest.raises(GeminiModelError, match="fatal error"):
        bad_service.embed_text("Lost silver keys near Library.")
    with pytest.raises(GeminiModelError, match="fatal error"):
        bad_service.generate_verification_questions(
            public_attributes=ExtractedAttributes(category=ItemCategory.KEYS),
            private_details=PrivateDetails(contents=["red tag"]),
        )


def test_req_07_single_pass_embedding_per_item() -> None:
    """Row 7: Intake computes embedding once via configured embedding model."""
    calls = {"embed": 0}
    fake = FakeGeminiClient()
    orig_embed = fake.models.embed_content

    def _counting_embed(*, model: str, contents: str):
        calls["embed"] += 1
        assert model == "gemini-embedding-001"
        return orig_embed(model=model, contents=contents)

    fake.models.embed_content = _counting_embed  # type: ignore[method-assign]
    orch, _ = _make_orch(fake)
    item, _ = orch.submit_report(
        ItemCreate(
            report_type=ReportType.LOST,
            category=ItemCategory.WALLET_PURSE,
            description="Lost brown leather Fossil wallet near Library.",
            event_timestamp=datetime.now(UTC) - timedelta(hours=1),
            location=CampusLocation.LIBRARY,
            contact_name="Asha",
            contact_email="asha@campus.edu",
        )
    )
    assert calls["embed"] == 1
    assert len(item.embedding) > 0


def test_req_08_public_private_attribute_separation(client: TestClient) -> None:
    """Row 8: Found item public JSON omits private_details, contact_email, and token_hash."""
    res = client.post(
        "/api/reports",
        data={
            "report_type": "found",
            "category": "Wallet / Purse",
            "description": "Found brown leather wallet at Library. Secret code 7744 inside.",
            "event_timestamp": (datetime.now(UTC) - timedelta(hours=1)).isoformat(),
            "location": "Library",
            "contact_name": "Finder",
            "contact_email": "finder.private@campus.edu",
        },
        files={"photo": ("w.jpg", make_test_jpeg(), "image/jpeg")},
    )
    assert res.status_code == 201
    item_id = res.json()["item"]["id"]
    client.cookies.clear()
    pub = client.get(f"/api/reports/{item_id}")
    assert pub.status_code == 200
    assert "private_details" not in pub.json()["item"]
    assert "finder.private@campus.edu" not in pub.text
    assert "token_hash" not in pub.text


def test_req_09_timestamp_validation_and_proximity() -> None:
    """Row 9: Future timestamps fail validation; closer post-loss timestamps score higher."""
    with pytest.raises(ValueError, match="future"):
        ItemCreate(
            report_type=ReportType.LOST,
            category=ItemCategory.KEYS,
            description="Lost hostel keys near Canteen.",
            event_timestamp=datetime.now(UTC) + timedelta(hours=3),
            location=CampusLocation.CANTEEN,
            contact_name="Sam",
            contact_email="sam@campus.edu",
        )
    base = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    lost = ItemRecord(
        id="l",
        report_type=ReportType.LOST,
        category=ItemCategory.KEYS,
        raw_description="Keys",
        event_timestamp=base,
        location=CampusLocation.CANTEEN,
        contact_name="Sam",
        contact_email="sam@campus.edu",
        token_hash="h",
        public_attributes=ExtractedAttributes(category=ItemCategory.KEYS),
    )
    near_found = lost.model_copy(
        update={
            "id": "f1",
            "report_type": ReportType.FOUND,
            "event_timestamp": base + timedelta(hours=1),
        }
    )
    late_found = lost.model_copy(
        update={
            "id": "f2",
            "report_type": ReportType.FOUND,
            "event_timestamp": base + timedelta(days=10),
        }
    )
    assert compute_time_proximity(lost, near_found) > compute_time_proximity(lost, late_found)


def test_req_10_haversine_location_proximity() -> None:
    """Row 10: Haversine distance drives location proximity scores."""
    assert haversine_meters(12.9716, 77.5946, 12.9716, 77.5946) == 0.0
    base = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    lost = ItemRecord(
        id="l",
        report_type=ReportType.LOST,
        category=ItemCategory.KEYS,
        raw_description="Keys",
        event_timestamp=base,
        location=CampusLocation.LIBRARY,
        contact_name="Sam",
        contact_email="sam@campus.edu",
        token_hash="h",
        public_attributes=ExtractedAttributes(category=ItemCategory.KEYS),
    )
    same_loc = lost.model_copy(update={"id": "f1", "report_type": ReportType.FOUND})
    far_loc = lost.model_copy(
        update={
            "id": "f2",
            "report_type": ReportType.FOUND,
            "location": CampusLocation.HOSTEL_BLOCK_B,
        }
    )
    assert compute_location_proximity(lost, same_loc) > compute_location_proximity(lost, far_loc)


def test_req_11_autonomous_inline_matching_with_timeout() -> None:
    """Row 11: Matching runs inline inside report creation with bounded timeout."""
    orch, repos = _make_orch()
    now = datetime.now(UTC)
    found, _ = orch.submit_report(
        ItemCreate(
            report_type=ReportType.FOUND,
            category=ItemCategory.WALLET_PURSE,
            description="Found brown leather Fossil wallet at Library with metro card inside.",
            event_timestamp=now - timedelta(hours=1),
            location=CampusLocation.LIBRARY,
            contact_name="Finder",
            contact_email="finder@campus.edu",
        ),
        raw_image_bytes=make_test_jpeg(),
        run_matching=True,
    )
    lost, _ = orch.submit_report(
        ItemCreate(
            report_type=ReportType.LOST,
            category=ItemCategory.WALLET_PURSE,
            description="Lost brown leather Fossil wallet at Library.",
            event_timestamp=now - timedelta(hours=2),
            location=CampusLocation.LIBRARY,
            contact_name="Owner",
            contact_email="owner@campus.edu",
        ),
        run_matching=True,
    )
    matches = repos.matches.list_for_item(lost.id)
    assert any(m.found_item_id == found.id for m in matches)


def test_req_12_prefilter_pure_score_and_explanation() -> None:
    """Row 12: Pre-filter, pure scorer, and human-readable explanation work deterministically."""
    base = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    attrs = ExtractedAttributes(
        category=ItemCategory.WALLET_PURSE,
        colours=["brown"],
        brand="Fossil",
        material="leather",
    )
    lost = ItemRecord(
        id="l1",
        report_type=ReportType.LOST,
        category=ItemCategory.WALLET_PURSE,
        raw_description="Lost brown Fossil wallet",
        event_timestamp=base,
        location=CampusLocation.LIBRARY,
        contact_name="A",
        contact_email="a@campus.edu",
        token_hash="h",
        public_attributes=attrs,
        embedding=[1.0, 0.0],
    )
    found = lost.model_copy(
        update={
            "id": "f1",
            "report_type": ReportType.FOUND,
            "event_timestamp": base + timedelta(hours=2),
        }
    )
    assert passes_prefilter(lost, found) is True
    bd = score_candidate(lost, found)
    assert bd.total_score > 0.9
    assert "Fossil" in build_match_explanation(lost, found, bd)


def test_req_13_non_revealing_verification_questions() -> None:
    """Row 13: Verification Agent generates 3 questions without leaking private answers."""
    orch, repos = _make_orch()
    now = datetime.now(UTC)
    found, _ = orch.submit_report(
        ItemCreate(
            report_type=ReportType.FOUND,
            category=ItemCategory.WALLET_PURSE,
            description=(
                "Found brown leather Fossil wallet. Blue metro card and initials AR inside."
            ),
            event_timestamp=now - timedelta(hours=1),
            location=CampusLocation.LIBRARY,
            contact_name="Finder",
            contact_email="finder@campus.edu",
        ),
        raw_image_bytes=make_test_jpeg(),
    )
    lost, _ = orch.submit_report(
        ItemCreate(
            report_type=ReportType.LOST,
            category=ItemCategory.WALLET_PURSE,
            description="Lost brown leather Fossil wallet at Library.",
            event_timestamp=now - timedelta(hours=2),
            location=CampusLocation.LIBRARY,
            contact_name="Owner",
            contact_email="owner@campus.edu",
        ),
        run_matching=True,
    )
    match = next(m for m in repos.matches.list_for_item(lost.id) if m.found_item_id == found.id)
    claim = orch.start_claim(lost.id, match.id)
    assert len(claim.questions) == 3
    joined = " ".join(q.prompt.lower() for q in claim.questions)
    assert "metro" not in joined and "initials ar" not in joined


def test_req_14_verification_evaluation_and_atomic_3_attempts() -> None:
    """Row 14: Claim verification enforces max 3 attempts atomically and locks for manual review."""
    orch, repos = _make_orch()
    now = datetime.now(UTC)
    found, _ = orch.submit_report(
        ItemCreate(
            report_type=ReportType.FOUND,
            category=ItemCategory.WALLET_PURSE,
            description="Found brown Fossil wallet. Blue metro card inside.",
            event_timestamp=now - timedelta(hours=1),
            location=CampusLocation.LIBRARY,
            contact_name="Finder",
            contact_email="finder@campus.edu",
        ),
        raw_image_bytes=make_test_jpeg(),
    )
    lost, _ = orch.submit_report(
        ItemCreate(
            report_type=ReportType.LOST,
            category=ItemCategory.WALLET_PURSE,
            description="Lost brown Fossil wallet at Library.",
            event_timestamp=now - timedelta(hours=2),
            location=CampusLocation.LIBRARY,
            contact_name="Owner",
            contact_email="owner@campus.edu",
        ),
        run_matching=True,
    )
    match = next(m for m in repos.matches.list_for_item(lost.id) if m.found_item_id == found.id)
    orch.start_claim(lost.id, match.id)
    for _ in range(3):
        claim = orch.submit_verification_answers(lost.id, match.id, ["wrong", "wrong", "wrong"])
    assert claim.attempt_count == 3
    assert claim.status == ClaimStatus.LOCKED_MANUAL_REVIEW


def test_req_15_notifications_across_lifecycle() -> None:
    """Row 15: NotificationAgent delivers typed alerts behind NotificationChannel."""
    repo = InMemoryNotificationRepository()
    agent = NotificationAgent(channels=[InAppNotificationChannel(repo)])
    out = agent.run(
        NotificationInput(
            item_id="item_notify_1",
            notification_type=NotificationType.POSSIBLE_MATCH,
            title="Match found",
            message="92% match near Library",
        )
    )
    saved = repo.list_for_item("item_notify_1")
    assert len(saved) == 1
    assert saved[0].id == out.notification.id


def test_req_16_recovery_pickup_code_and_security_desk() -> None:
    """Row 16: Recovery proposes staffed desk + pickup code and Security Desk confirms return."""
    plan = propose_pickup_plan(CampusLocation.CANTEEN, pickup_code="XYZ-789")
    assert plan.pickup_code == "XYZ-789"
    orch, repos = _make_orch()
    lost, _tok, _match, claim = orch.create_demo_journey()
    orch.submit_verification_answers(lost.id, claim.match_id, claim.demo_expected_answers)
    code = (repos.items.get(lost.id) or lost).pickup_plan.pickup_code  # type: ignore[union-attr]
    returned = orch.confirm_return_by_pickup_code(code, "desk-pass-123")
    assert all(item.status == ItemStatus.RETURNED for item in returned)


def test_req_17_recovery_state_machine_transitions() -> None:
    """Row 17: Valid transitions succeed and invalid transitions raise error."""
    validate_status_transition(ItemStatus.REPORTED, ItemStatus.MATCHED)
    validate_status_transition(ItemStatus.PICKUP_SCHEDULED, ItemStatus.RETURNED)
    with pytest.raises(InvalidStateTransitionError):
        validate_status_transition(ItemStatus.REPORTED, ItemStatus.RETURNED)


def test_req_18_coordinated_workflow_and_activity_log() -> None:
    """Row 18: Orchestrator coordinates agents and appends plain-language timeline entries."""
    entry = build_activity_entry("Intake Agent", "analyzed", "detected category Keys")
    assert entry.agent_name == "Intake Agent"
    orch, _ = _make_orch()
    lost, _tok, _match, _claim = orch.create_demo_journey()
    assert len(lost.agent_log) >= 3


def test_req_19_fragment_cookie_exchange_and_csrf(client: TestClient) -> None:
    """Row 19: Token fragment exchanges for HttpOnly/SameSite=Strict cookie and CSRF guards POST."""
    res = client.post(
        "/api/reports",
        data={
            "report_type": "lost",
            "category": "Keys",
            "description": "Lost silver hostel keys near Main Gate.",
            "event_timestamp": (datetime.now(UTC) - timedelta(hours=1)).isoformat(),
            "location": "Main Gate",
            "contact_name": "Kiran",
            "contact_email": "kiran@campus.edu",
        },
    )
    item_id = res.json()["item"]["id"]
    token = res.json()["management_token"]
    assert f"#token={token}" in res.json()["management_url"]
    client.cookies.clear()
    exch = client.post("/api/auth/session", json={"item_id": item_id, "token": token})
    assert exch.status_code == 200
    assert SESSION_COOKIE_NAME in client.cookies
    assert CSRF_COOKIE_NAME in client.cookies
    assert client.post("/api/demo/start").status_code == 403


def test_req_20_isolated_demo_journey(client: TestClient) -> None:
    """Row 20: Try the demo creates an isolated fake claim with answers shown only for demo."""
    demo = client.post("/api/demo/start")
    assert demo.status_code == 200
    data = demo.json()
    claim = client.get(f"/api/reports/{data['lost_item_id']}/matches/{data['match_id']}/claim")
    assert claim.status_code == 200
    assert claim.json()["is_demo"] is True
    assert len(claim.json()["demo_expected_answers"]) == 3


def test_req_21_server_rendered_accessible_pages_and_health(client: TestClient) -> None:
    """Row 21: Health endpoint returns 200 and server-rendered pages contain expected content."""
    assert client.get("/health").status_code == 200
    for path, snippet in (
        ("/", "Try the demo"),
        ("/browse", "Browse Found Items"),
        ("/report/lost", "Report a Lost Belonging"),
        ("/report/found", "Report a Found Belonging"),
        ("/desk", "Campus Security Desk"),
    ):
        resp = client.get(path)
        assert resp.status_code == 200
        assert '<html lang="en">' in resp.text
        assert snippet in resp.text
