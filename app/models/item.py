"""Item report input, storage, and redacted view models."""

from datetime import UTC, datetime, timedelta

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.models.agent_log import AgentActivityEntry
from app.models.enums import CampusLocation, ItemCategory, ItemStatus, ReportType


def ensure_utc(value: datetime) -> datetime:
    """Normalize naive datetimes to UTC and convert aware datetimes to UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class ItemCreate(BaseModel):
    """Validated user submission for a lost or found report."""

    report_type: ReportType
    category: ItemCategory
    description: str = Field(min_length=10, max_length=1000)
    event_timestamp: datetime
    location: CampusLocation
    contact_name: str = Field(min_length=2, max_length=100)
    contact_email: EmailStr

    @field_validator("description", "contact_name")
    @classmethod
    def strip_text(cls, value: str) -> str:
        """Trim surrounding whitespace and reject blank strings."""
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("Field cannot be blank.")
        return cleaned

    @field_validator("event_timestamp")
    @classmethod
    def validate_not_future(cls, value: datetime) -> datetime:
        """Ensure reported event timestamp is not in the future."""
        normalized = ensure_utc(value)
        if normalized > datetime.now(UTC) + timedelta(minutes=5):
            raise ValueError("Event timestamp cannot be in the future.")
        return normalized


class ExtractedAttributes(BaseModel):
    """Public structured attributes extracted by the Intake Agent."""

    category: ItemCategory
    sub_type: str = Field(default="unknown", max_length=80)
    colours: list[str] = Field(default_factory=list, max_length=8)
    brand: str = Field(default="", max_length=80)
    material: str = Field(default="", max_length=80)
    distinguishing_marks: list[str] = Field(default_factory=list, max_length=10)
    visible_text: list[str] = Field(default_factory=list, max_length=10)
    normalized_description: str = Field(default="", max_length=500)
    contains_personal_id: bool = False


class PrivateDetails(BaseModel):
    """Hidden item details used strictly for ownership verification."""

    hidden_marks: list[str] = Field(default_factory=list, max_length=10)
    contents: list[str] = Field(default_factory=list, max_length=10)
    engraved_or_inside_details: str = Field(default="", max_length=300)
    verification_facts: list[str] = Field(default_factory=list, max_length=10)


class PickupPlan(BaseModel):
    """Recovery instructions and one-time pickup code."""

    location: CampusLocation
    desk_label: str = Field(max_length=120)
    pickup_code: str = Field(min_length=4, max_length=16)
    scheduled_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    instructions: str = Field(max_length=400)


class ItemRecord(BaseModel):
    """Internal database representation of a lost or found report."""

    id: str
    report_type: ReportType
    category: ItemCategory
    raw_description: str
    event_timestamp: datetime
    location: CampusLocation
    contact_name: str
    contact_email: str
    token_hash: str
    status: ItemStatus = ItemStatus.REPORTED
    public_attributes: ExtractedAttributes
    private_details: PrivateDetails = Field(default_factory=PrivateDetails)
    embedding: list[float] = Field(default_factory=list)
    public_image_key: str | None = None
    original_image_key: str | None = None
    is_id_redacted: bool = False
    agent_log: list[AgentActivityEntry] = Field(default_factory=list)
    pickup_plan: PickupPlan | None = None
    is_demo: bool = False
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class PublicItemView(BaseModel):
    """Redacted public view of an item; never exposes private details, emails, or tokens."""

    id: str
    report_type: ReportType
    category: ItemCategory
    description_summary: str
    event_timestamp: datetime
    location: CampusLocation
    status: ItemStatus
    public_attributes: ExtractedAttributes
    has_image: bool
    public_image_url: str | None = None
    is_id_redacted: bool
    is_demo: bool = False
    agent_log: list[AgentActivityEntry]
    created_at: datetime
    updated_at: datetime


class OwnerItemView(PublicItemView):
    """Owner view authenticated via management token; includes pickup plan when ready."""

    contact_name: str
    pickup_plan: PickupPlan | None = None
    has_original_image: bool = False
