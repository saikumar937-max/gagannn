"""Unit tests for the Recovery Coordinator state machine transitions."""

from datetime import UTC, datetime

import pytest

from app.agents.recovery import (
    InvalidStateTransitionError,
    RecoveryCoordinatorAgent,
    RecoveryInput,
    validate_status_transition,
)
from app.models import (
    CampusLocation,
    ExtractedAttributes,
    ItemCategory,
    ItemRecord,
    ItemStatus,
    ReportType,
)


def _sample_item(status: ItemStatus = ItemStatus.REPORTED) -> ItemRecord:
    return ItemRecord(
        id="item_sm_1",
        report_type=ReportType.LOST,
        category=ItemCategory.KEYS,
        raw_description="Silver keys lost near Library",
        event_timestamp=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
        location=CampusLocation.LIBRARY,
        contact_name="Sam",
        contact_email="sam@campus.edu",
        token_hash="hash",
        status=status,
        public_attributes=ExtractedAttributes(
            category=ItemCategory.KEYS,
            normalized_description="Keys: silver keys",
        ),
    )


def test_valid_full_recovery_lifecycle() -> None:
    """Items transition cleanly through the full recovery lifecycle to closed."""
    agent = RecoveryCoordinatorAgent()
    item = _sample_item(ItemStatus.REPORTED)

    for next_status in (
        ItemStatus.MATCHED,
        ItemStatus.CLAIMED,
        ItemStatus.VERIFIED,
        ItemStatus.PICKUP_SCHEDULED,
        ItemStatus.RETURNED,
        ItemStatus.CLOSED,
    ):
        out = agent.run(
            RecoveryInput(
                item=item,
                target_status=next_status,
                found_location=CampusLocation.CANTEEN,
            )
        )
        item = out.item
        assert item.status == next_status
        if next_status == ItemStatus.PICKUP_SCHEDULED:
            assert out.pickup_plan is not None
            assert out.pickup_plan.pickup_code


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (ItemStatus.REPORTED, ItemStatus.RETURNED),
        (ItemStatus.REPORTED, ItemStatus.VERIFIED),
        (ItemStatus.MATCHED, ItemStatus.PICKUP_SCHEDULED),
        (ItemStatus.RETURNED, ItemStatus.MATCHED),
        (ItemStatus.CLOSED, ItemStatus.REPORTED),
        (ItemStatus.EXPIRED, ItemStatus.CLAIMED),
    ],
)
def test_invalid_transitions_rejected(current: ItemStatus, target: ItemStatus) -> None:
    """Invalid status transitions raise InvalidStateTransitionError."""
    with pytest.raises(InvalidStateTransitionError):
        validate_status_transition(current, target)
