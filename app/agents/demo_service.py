"""Isolated 2-minute demo journey builder for the Home page shortcut."""

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from app.models.claim import ClaimRecord
from app.models.enums import CampusLocation, ItemCategory, ReportType
from app.models.item import ItemCreate, ItemRecord
from app.models.match import MatchRecord

if TYPE_CHECKING:
    from app.agents.orchestrator import AgentOrchestrator

_DEMO_EXPECTED_ANSWERS = [
    "Engraved initials DM inside the flap and a blue metro pass",
    "Yellow library sticker inside the wallet",
    "Blue metro pass and yellow library sticker",
]


def _create_demo_pair(orchestrator: "AgentOrchestrator") -> tuple[ItemRecord, ItemRecord, str]:
    """Create the fake found + lost demo items and run inline matching."""
    now = datetime.now(UTC)
    found_item, _ = orchestrator.submit_report(
        ItemCreate(
            report_type=ReportType.FOUND,
            category=ItemCategory.WALLET_PURSE,
            description=(
                "Demo brown leather Fossil wallet found at Library reading room. "
                "Inside there is a blue metro pass, a yellow library sticker, and "
                "engraved initials DM inside the flap."
            ),
            event_timestamp=now - timedelta(hours=2),
            location=CampusLocation.LIBRARY,
            contact_name="Demo Finder",
            contact_email="demo.finder@campus.edu",
        ),
        allow_text_only_found=True,
        is_demo=True,
        run_matching=False,
    )
    lost_item, lost_token = orchestrator.submit_report(
        ItemCreate(
            report_type=ReportType.LOST,
            category=ItemCategory.WALLET_PURSE,
            description="Demo lost brown leather Fossil wallet near the Library reading room.",
            event_timestamp=now - timedelta(hours=4),
            location=CampusLocation.LIBRARY,
            contact_name="Demo Student",
            contact_email="demo.student@campus.edu",
        ),
        is_demo=True,
        run_matching=True,
    )
    return found_item, lost_item, lost_token


def create_isolated_demo_journey(
    orchestrator: "AgentOrchestrator",
) -> tuple[ItemRecord, str, MatchRecord, ClaimRecord]:
    """Create a fresh fake lost/found pair, match, and claim with sample answers."""
    found_item, lost_item, lost_token = _create_demo_pair(orchestrator)
    matches = orchestrator.repos.matches.list_for_item(lost_item.id)
    target_match = next((m for m in matches if m.found_item_id == found_item.id), matches[0])
    claim = orchestrator.start_claim(
        lost_item.id,
        target_match.id,
        demo_expected_answers=list(_DEMO_EXPECTED_ANSWERS),
    )
    refreshed_lost = orchestrator.repos.items.get(lost_item.id) or lost_item
    return refreshed_lost, lost_token, target_match, claim
