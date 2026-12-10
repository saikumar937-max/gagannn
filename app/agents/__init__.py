"""Multi-agent system for intake, matching, verification, notifications, and recovery."""

from app.agents.intake import IntakeAgent, IntakeInput, IntakeOutput
from app.agents.matching import (
    MatchingAgent,
    MatchingInput,
    MatchingOutput,
    cosine_similarity,
    passes_prefilter,
    score_candidate,
)
from app.agents.notification import (
    InAppNotificationChannel,
    NotificationAgent,
    NotificationChannel,
    NotificationInput,
    NotificationOutput,
)
from app.agents.orchestrator import AgentOrchestrator
from app.agents.recovery import (
    ALLOWED_STATUS_TRANSITIONS,
    InvalidStateTransitionError,
    RecoveryCoordinatorAgent,
    RecoveryInput,
    RecoveryOutput,
    validate_status_transition,
)
from app.agents.verification import (
    VerificationAgent,
    VerificationEvaluateInput,
    VerificationEvaluateOutput,
    VerificationQuestionsInput,
    VerificationQuestionsOutput,
)

__all__ = [
    "ALLOWED_STATUS_TRANSITIONS",
    "AgentOrchestrator",
    "InAppNotificationChannel",
    "IntakeAgent",
    "IntakeInput",
    "IntakeOutput",
    "InvalidStateTransitionError",
    "MatchingAgent",
    "MatchingInput",
    "MatchingOutput",
    "NotificationAgent",
    "NotificationChannel",
    "NotificationInput",
    "NotificationOutput",
    "RecoveryCoordinatorAgent",
    "RecoveryInput",
    "RecoveryOutput",
    "VerificationAgent",
    "VerificationEvaluateInput",
    "VerificationEvaluateOutput",
    "VerificationQuestionsInput",
    "VerificationQuestionsOutput",
    "cosine_similarity",
    "passes_prefilter",
    "score_candidate",
    "validate_status_transition",
]
