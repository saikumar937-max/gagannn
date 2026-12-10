"""Match candidate scoring and explanation models."""

from datetime import UTC, datetime

from pydantic import BaseModel, Field

from app.models.enums import CampusLocation, ItemCategory, ItemStatus


class MatchScoreBreakdown(BaseModel):
    """Transparent component scores for an autonomous match."""

    embedding_similarity: float = Field(ge=0.0, le=1.0)
    attribute_overlap: float = Field(ge=0.0, le=1.0)
    time_proximity: float = Field(ge=0.0, le=1.0)
    location_proximity: float = Field(ge=0.0, le=1.0)
    total_score: float = Field(ge=0.0, le=1.0)


class MatchRecord(BaseModel):
    """Stored match connecting a lost report with a found report."""

    id: str
    lost_item_id: str
    found_item_id: str
    score: float = Field(ge=0.0, le=1.0)
    breakdown: MatchScoreBreakdown
    explanation: str = Field(min_length=5, max_length=400)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class MatchPublicView(BaseModel):
    """Public summary of a candidate match shown on a report detail page."""

    id: str
    lost_item_id: str
    found_item_id: str
    counterpart_id: str
    counterpart_category: ItemCategory
    counterpart_location: CampusLocation
    counterpart_timestamp: datetime
    counterpart_summary: str
    counterpart_status: ItemStatus
    counterpart_image_url: str | None = None
    score: float
    breakdown: MatchScoreBreakdown
    explanation: str
    created_at: datetime
