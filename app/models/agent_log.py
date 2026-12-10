"""Agent activity timeline log entry model."""

from datetime import UTC, datetime

from pydantic import BaseModel, Field


class AgentActivityEntry(BaseModel):
    """Single audit entry emitted by an agent for an item timeline."""

    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    agent_name: str = Field(min_length=2, max_length=60)
    action: str = Field(min_length=2, max_length=80)
    summary: str = Field(min_length=2, max_length=400)
