"""Base agent protocol and timeline activity logging helpers."""

from abc import ABC, abstractmethod
from datetime import UTC, datetime

from pydantic import BaseModel

from app.models.agent_log import AgentActivityEntry


class BaseAgent[InputT: BaseModel, OutputT: BaseModel](ABC):
    """Abstract single-responsibility agent with typed input and output."""

    name: str

    @abstractmethod
    def run(self, payload: InputT) -> OutputT:
        """Execute this agent's single responsibility."""


def build_activity_entry(agent_name: str, action: str, summary: str) -> AgentActivityEntry:
    """Create a timestamped timeline entry for an item's agent activity log."""
    return AgentActivityEntry(
        timestamp=datetime.now(UTC),
        agent_name=agent_name,
        action=action,
        summary=summary[:395],
    )
