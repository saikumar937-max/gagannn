"""Verification Agent: generates 3 non-revealing questions and evaluates ownership claims."""

from datetime import UTC, datetime

from pydantic import BaseModel

from app.agents.base import BaseAgent, build_activity_entry
from app.config import MAX_CLAIM_ATTEMPTS, VERIFICATION_CONFIDENCE_THRESHOLD
from app.models.agent_log import AgentActivityEntry
from app.models.claim import ClaimRecord, QuestionVerdict, VerificationQuestion
from app.models.enums import ClaimStatus
from app.models.item import ItemRecord
from app.services.gemini_client import GeminiService, has_sufficient_private_details


class VerificationQuestionsInput(BaseModel):
    """Typed input for generating 3 ownership verification questions."""

    claim: ClaimRecord
    found_item: ItemRecord


class VerificationQuestionsOutput(BaseModel):
    """Typed output containing generated questions and log entry."""

    claim: ClaimRecord
    questions: list[VerificationQuestion]
    activity_entry: AgentActivityEntry


class VerificationEvaluateInput(BaseModel):
    """Typed input for evaluating a claimant's 3 answers."""

    claim: ClaimRecord
    found_item: ItemRecord
    answers: list[str]


class VerificationEvaluateOutput(BaseModel):
    """Typed output containing verdict, updated attempt count, and log entry."""

    claim: ClaimRecord
    approved: bool
    locked: bool
    verdicts: list[QuestionVerdict]
    overall_confidence: float
    activity_entry: AgentActivityEntry


class VerificationAgent(BaseAgent[VerificationEvaluateInput, VerificationEvaluateOutput]):
    """Generates non-revealing ownership questions and verifies claimant answers."""

    name = "Verification Agent"

    def __init__(
        self,
        gemini: GeminiService,
        confidence_threshold: float = VERIFICATION_CONFIDENCE_THRESHOLD,
        max_attempts: int = MAX_CLAIM_ATTEMPTS,
    ) -> None:
        self.gemini = gemini
        self.confidence_threshold = confidence_threshold
        self.max_attempts = max_attempts

    def generate_questions(
        self,
        payload: VerificationQuestionsInput,
    ) -> VerificationQuestionsOutput:
        """Generate 3 ownership questions or route sparse items straight to manual review."""
        if not has_sufficient_private_details(payload.found_item.private_details):
            return self._sparse_manual_review_output(payload.claim)
        questions = self.gemini.generate_verification_questions(
            public_attributes=payload.found_item.public_attributes,
            private_details=payload.found_item.private_details,
        )
        updated = payload.claim.model_copy(
            update={
                "questions": questions,
                "status": ClaimStatus.AWAITING_ANSWERS,
                "updated_at": datetime.now(UTC),
            }
        )
        entry = build_activity_entry(
            self.name,
            "questions_generated",
            "generated 3 non-revealing ownership verification questions from private details",
        )
        return VerificationQuestionsOutput(claim=updated, questions=questions, activity_entry=entry)

    def _sparse_manual_review_output(self, claim: ClaimRecord) -> VerificationQuestionsOutput:
        """Route claims with insufficient private details straight to Security Desk review."""
        locked_claim = claim.model_copy(
            update={
                "questions": [],
                "status": ClaimStatus.LOCKED_MANUAL_REVIEW,
                "manual_review_flagged": True,
                "summary_message": (
                    "Insufficient private details were recorded on this found item to run "
                    "automated verification. Routed directly to Security Desk manual review."
                ),
                "updated_at": datetime.now(UTC),
            }
        )
        entry = build_activity_entry(
            self.name,
            "manual_review_insufficient_details",
            "insufficient private details; routed directly to manual security desk review",
        )
        return VerificationQuestionsOutput(claim=locked_claim, questions=[], activity_entry=entry)

    def run(self, payload: VerificationEvaluateInput) -> VerificationEvaluateOutput:
        """Evaluate claimant answers, enforce max 3 attempts, and lock on failure or AI error."""
        claim = payload.claim
        if (
            claim.status == ClaimStatus.LOCKED_MANUAL_REVIEW
            or claim.attempt_count >= self.max_attempts
        ):
            return self._already_locked_output(claim)
        verdicts, confidence, summary, ai_failed = self.gemini.evaluate_verification_answers(
            questions=claim.questions,
            private_details=payload.found_item.private_details,
            answers=payload.answers,
        )
        return self._build_attempt_output(claim, verdicts, confidence, summary, ai_failed)

    def _already_locked_output(self, claim: ClaimRecord) -> VerificationEvaluateOutput:
        """Return locked output when claim has already hit max attempts."""
        locked = claim.model_copy(
            update={
                "status": ClaimStatus.LOCKED_MANUAL_REVIEW,
                "manual_review_flagged": True,
                "summary_message": (
                    "Maximum 3 verification attempts reached. Flagged for manual review "
                    "at the Campus Security Desk."
                ),
                "updated_at": datetime.now(UTC),
            }
        )
        entry = build_activity_entry(
            self.name,
            "claim_locked",
            "claim locked after 3 attempts; flagged for manual security desk review",
        )
        return VerificationEvaluateOutput(
            claim=locked,
            approved=False,
            locked=True,
            verdicts=locked.last_verdicts,
            overall_confidence=locked.overall_confidence,
            activity_entry=entry,
        )

    def _build_attempt_output(
        self,
        claim: ClaimRecord,
        verdicts: list[QuestionVerdict],
        confidence: float,
        summary: str,
        ai_failed: bool,
    ) -> VerificationEvaluateOutput:
        """Compute updated claim status and log entry for one evaluation attempt."""
        passed_count = sum(1 for v in verdicts if v.passed)
        next_attempts = claim.attempt_count + 1
        approved, locked, new_status, msg, action = self._resolve_outcome(
            passed_count, next_attempts, confidence, summary, ai_failed
        )
        updated = claim.model_copy(
            update={
                "attempt_count": next_attempts,
                "status": new_status,
                "last_verdicts": verdicts,
                "overall_confidence": confidence,
                "manual_review_flagged": locked,
                "summary_message": msg,
                "updated_at": datetime.now(UTC),
            }
        )
        entry = build_activity_entry(
            self.name, action, f"attempt {next_attempts}/{self.max_attempts}: {msg}"
        )
        return VerificationEvaluateOutput(
            claim=updated,
            approved=approved,
            locked=locked,
            verdicts=verdicts,
            overall_confidence=confidence,
            activity_entry=entry,
        )

    def _resolve_outcome(
        self,
        passed_count: int,
        next_attempts: int,
        confidence: float,
        summary: str,
        ai_failed: bool,
    ) -> tuple[bool, bool, ClaimStatus, str, str]:
        """Determine (approved, locked, status, message, action) from verdict metrics."""
        if ai_failed:
            msg = "AI verification unavailable; never auto-approved. Routed to Security Desk."
            return False, True, ClaimStatus.LOCKED_MANUAL_REVIEW, msg, "ai_fallback_manual_review"
        if confidence >= self.confidence_threshold and passed_count >= 2:
            msg = f"Ownership verified ({passed_count}/3 matched, confidence {confidence:.0%})."
            return True, False, ClaimStatus.VERIFIED, msg, "verification_approved"
        if next_attempts >= self.max_attempts:
            msg = (
                f"Verification failed on attempt {next_attempts}/{self.max_attempts}. "
                "Claim locked for manual review at the Security Desk."
            )
            return False, True, ClaimStatus.LOCKED_MANUAL_REVIEW, msg, "claim_locked_manual_review"
        remaining = self.max_attempts - next_attempts
        msg = (
            f"Confidence {confidence:.0%} below {self.confidence_threshold:.0%}. "
            f"{remaining} attempt(s) remaining. {summary}"
        )
        return False, False, ClaimStatus.REJECTED, msg, "verification_rejected"
