"""Notification and recovery transition helpers used by AgentOrchestrator."""

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from app.agents.notification import NotificationInput
from app.agents.recovery import RecoveryInput
from app.models.agent_log import AgentActivityEntry
from app.models.claim import ClaimRecord
from app.models.enums import ClaimStatus, ItemStatus, NotificationType, ReportType
from app.models.item import ItemRecord
from app.models.match import MatchRecord
from app.security import generate_pickup_code

if TYPE_CHECKING:
    from app.agents.orchestrator import AgentOrchestrator


def append_log(item: ItemRecord, entry: AgentActivityEntry) -> ItemRecord:
    """Append an agent activity entry to an item copy; returns updated ItemRecord."""
    return item.model_copy(
        update={"agent_log": [*item.agent_log, entry], "updated_at": datetime.now(UTC)}
    )


def notify_and_log(
    orch: "AgentOrchestrator",
    item: ItemRecord,
    notification_type: NotificationType,
    title: str,
    message: str,
    related_match_id: str | None = None,
) -> ItemRecord:
    """Dispatch a notification and append its activity entry to the item's log."""
    notif = orch.notification_agent.run(
        NotificationInput(
            item_id=item.id,
            notification_type=notification_type,
            title=title,
            message=message,
            related_match_id=related_match_id,
        )
    )
    return append_log(item, notif.activity_entry)


def transition_if_needed(
    orch: "AgentOrchestrator", item: ItemRecord, target: ItemStatus
) -> ItemRecord:
    """Advance item to target status only when an earlier state requires it."""
    if item.status == target:
        return item
    if target == ItemStatus.MATCHED and item.status == ItemStatus.REPORTED:
        return orch.recovery_agent.run(RecoveryInput(item=item, target_status=target)).item
    if target == ItemStatus.CLAIMED and item.status in (ItemStatus.REPORTED, ItemStatus.MATCHED):
        return orch.recovery_agent.run(RecoveryInput(item=item, target_status=target)).item
    return item


def advance_to_pickup(
    orch: "AgentOrchestrator", item: ItemRecord, found_item: ItemRecord, shared_code: str
) -> ItemRecord:
    """Advance item through claimed -> verified -> pickup_scheduled with shared pickup code."""
    current = transition_if_needed(orch, item, ItemStatus.CLAIMED)
    if current.status == ItemStatus.CLAIMED:
        current = orch.recovery_agent.run(
            RecoveryInput(item=current, target_status=ItemStatus.VERIFIED)
        ).item
    if current.status == ItemStatus.VERIFIED:
        current = orch.recovery_agent.run(
            RecoveryInput(
                item=current,
                target_status=ItemStatus.PICKUP_SCHEDULED,
                found_location=found_item.location,
                shared_pickup_code=shared_code,
            )
        ).item
    return current


def notify_matched_counterpart(
    orch: "AgentOrchestrator",
    source: ItemRecord,
    match: MatchRecord,
    entry: AgentActivityEntry,
) -> None:
    """Update matched counterpart item status, activity log, and notification."""
    cp_id = match.found_item_id if source.report_type == ReportType.LOST else match.lost_item_id
    cp = orch.repos.items.get(cp_id)
    if cp is None:
        return
    cp = append_log(cp, entry)
    cp = transition_if_needed(orch, cp, ItemStatus.MATCHED)
    cp = notify_and_log(
        orch,
        cp,
        NotificationType.POSSIBLE_MATCH,
        "Possible match found",
        f"Match ({match.score:.0%}): {match.explanation}.",
        match.id,
    )
    orch.repos.items.save(cp)


def notify_after_claim_start(
    orch: "AgentOrchestrator",
    lost: ItemRecord,
    found: ItemRecord,
    claim: ClaimRecord,
    match_id: str,
) -> tuple[ItemRecord, ItemRecord]:
    """Send notifications after starting a claim (questions ready or immediate manual review)."""
    if claim.status == ClaimStatus.LOCKED_MANUAL_REVIEW:
        msg = "Insufficient private details; flagged for manual Security Desk verification."
        return (
            notify_and_log(
                orch, lost, NotificationType.MANUAL_REVIEW_REQUIRED, "Manual review", msg, match_id
            ),
            notify_and_log(
                orch, found, NotificationType.MANUAL_REVIEW_REQUIRED, "Manual review", msg, match_id
            ),
        )
    lost = notify_and_log(
        orch,
        lost,
        NotificationType.QUESTIONS_WAITING,
        "Ownership verification questions ready",
        "Answer the 3 verification questions to confirm this item belongs to you.",
        match_id,
    )
    return lost, found


def finalize_approved_claim(
    orch: "AgentOrchestrator", lost: ItemRecord, found: ItemRecord, match_id: str
) -> tuple[ItemRecord, ItemRecord]:
    """Schedule pickup with shared code and notify both parties."""
    code = generate_pickup_code()
    lost = advance_to_pickup(orch, lost, found, code)
    found = advance_to_pickup(orch, found, found, code)
    plan = lost.pickup_plan
    desk = f"{plan.desk_label} ({plan.location.value})" if plan else "Security Desk"
    pickup_msg = f"Pickup arranged at {desk}. Use one-time pickup code {code}."
    for target in (lost, found):
        upd = notify_and_log(
            orch, target, NotificationType.VERIFIED, "Ownership verified", "Verified.", match_id
        )
        upd = notify_and_log(
            orch, upd, NotificationType.PICKUP_ARRANGED, "Pickup scheduled", pickup_msg, match_id
        )
        if upd.id == lost.id:
            lost = upd
        else:
            found = upd
    return lost, found


def notify_locked_claim(
    orch: "AgentOrchestrator", lost: ItemRecord, found: ItemRecord, match_id: str
) -> tuple[ItemRecord, ItemRecord]:
    """Notify both parties when claim verification is locked for manual Security Desk review."""
    msg = "Claim flagged for manual review at the Security Desk."
    return (
        notify_and_log(
            orch, lost, NotificationType.MANUAL_REVIEW_REQUIRED, "Manual review", msg, match_id
        ),
        notify_and_log(
            orch, found, NotificationType.MANUAL_REVIEW_REQUIRED, "Manual review", msg, match_id
        ),
    )


def update_counterparts_returned(orch: "AgentOrchestrator", updated: ItemRecord) -> None:
    """Mark any pickup-scheduled counterpart items as returned."""
    for match in orch.repos.matches.list_for_item(updated.id):
        cp_id = (
            match.found_item_id if updated.report_type == ReportType.LOST else match.lost_item_id
        )
        cp = orch.repos.items.get(cp_id)
        if cp and cp.status == ItemStatus.PICKUP_SCHEDULED:
            cp_out = orch.recovery_agent.run(
                RecoveryInput(item=cp, target_status=ItemStatus.RETURNED)
            )
            cp_upd = notify_and_log(
                orch,
                cp_out.item,
                NotificationType.RETURNED,
                "Item returned to owner",
                "The matched item has been picked up and marked as returned.",
                match.id,
            )
            orch.repos.items.save(cp_upd)
