"""Recovery Coordinator Agent: enforces item lifecycle state machine and pickup planning."""

from datetime import UTC, datetime

from pydantic import BaseModel

from app.agents.base import BaseAgent, build_activity_entry
from app.models.agent_log import AgentActivityEntry
from app.models.enums import CampusLocation, ItemStatus
from app.models.item import ItemRecord, PickupPlan
from app.security import generate_pickup_code
from app.services.geo import nearest_staffed_location


class InvalidStateTransitionError(ValueError):
    """Raised when an item status transition violates the recovery state machine."""


ALLOWED_STATUS_TRANSITIONS: dict[ItemStatus, frozenset[ItemStatus]] = {
    ItemStatus.REPORTED: frozenset(
        {ItemStatus.MATCHED, ItemStatus.CLAIMED, ItemStatus.CLOSED, ItemStatus.EXPIRED}
    ),
    ItemStatus.MATCHED: frozenset({ItemStatus.CLAIMED, ItemStatus.CLOSED, ItemStatus.EXPIRED}),
    ItemStatus.CLAIMED: frozenset(
        {ItemStatus.VERIFIED, ItemStatus.MATCHED, ItemStatus.CLOSED, ItemStatus.EXPIRED}
    ),
    ItemStatus.VERIFIED: frozenset({ItemStatus.PICKUP_SCHEDULED, ItemStatus.CLOSED}),
    ItemStatus.PICKUP_SCHEDULED: frozenset({ItemStatus.RETURNED, ItemStatus.CLOSED}),
    ItemStatus.RETURNED: frozenset({ItemStatus.CLOSED}),
    ItemStatus.CLOSED: frozenset(),
    ItemStatus.EXPIRED: frozenset(),
}


def validate_status_transition(current: ItemStatus, target: ItemStatus) -> None:
    """Validate an item status transition against ALLOWED_STATUS_TRANSITIONS."""
    allowed = ALLOWED_STATUS_TRANSITIONS.get(current, frozenset())
    if target not in allowed:
        raise InvalidStateTransitionError(
            f"Invalid item status transition: {current.value} -> {target.value}"
        )


def propose_pickup_plan(
    found_location: CampusLocation,
    pickup_code: str | None = None,
) -> PickupPlan:
    """Select the nearest staffed campus desk and generate a one-time pickup code."""
    desk = nearest_staffed_location(found_location)
    code = pickup_code or generate_pickup_code()
    return PickupPlan(
        location=desk.name,
        desk_label=desk.desk_label,
        pickup_code=code,
        scheduled_at=datetime.now(UTC),
        instructions=(
            f"Bring your campus ID and present pickup code {code} at "
            f"{desk.desk_label} ({desk.name.value}) to collect the item."
        ),
    )


class RecoveryInput(BaseModel):
    """Typed input for transitioning an item or arranging recovery pickup."""

    item: ItemRecord
    target_status: ItemStatus
    found_location: CampusLocation | None = None
    shared_pickup_code: str | None = None


class RecoveryOutput(BaseModel):
    """Typed output with updated item state, optional pickup plan, and log entry."""

    item: ItemRecord
    pickup_plan: PickupPlan | None = None
    activity_entry: AgentActivityEntry


class RecoveryCoordinatorAgent(BaseAgent[RecoveryInput, RecoveryOutput]):
    """Coordinates status transitions and pickup logistics after ownership verification."""

    name = "Recovery Coordinator Agent"

    def run(self, payload: RecoveryInput) -> RecoveryOutput:
        """Transition item status safely and attach pickup plan when scheduling pickup."""
        item = payload.item
        validate_status_transition(item.status, payload.target_status)

        pickup_plan = item.pickup_plan
        if payload.target_status == ItemStatus.PICKUP_SCHEDULED:
            origin = payload.found_location or item.location
            pickup_plan = propose_pickup_plan(origin, pickup_code=payload.shared_pickup_code)

        summary = f"status {item.status.value} -> {payload.target_status.value}"
        if pickup_plan and payload.target_status == ItemStatus.PICKUP_SCHEDULED:
            summary += (
                f"; assigned pickup at {pickup_plan.desk_label} ({pickup_plan.location.value})"
            )

        entry = build_activity_entry(self.name, "status_transition", summary)
        updated = item.model_copy(
            update={
                "status": payload.target_status,
                "pickup_plan": pickup_plan,
                "agent_log": [*item.agent_log, entry],
                "updated_at": datetime.now(UTC),
            }
        )
        return RecoveryOutput(item=updated, pickup_plan=pickup_plan, activity_entry=entry)
