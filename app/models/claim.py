"""Ownership verification and claim workflow models."""

from datetime import UTC, datetime

from pydantic import BaseModel, Field, field_validator

from app.models.enums import ClaimStatus


class VerificationQuestion(BaseModel):
    """Non-revealing question generated from a found item's private details."""

    index: int = Field(ge=1, le=3)
    prompt: str = Field(min_length=5, max_length=300)


class QuestionVerdict(BaseModel):
    """Per-question evaluation verdict."""

    index: int = Field(ge=1, le=3)
    passed: bool
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str = Field(max_length=250)


class ClaimSubmission(BaseModel):
    """Three ownership verification answers submitted by a claimant."""

    answers: list[str] = Field(min_length=3, max_length=3)

    @field_validator("answers")
    @classmethod
    def validate_answers(cls, value: list[str]) -> list[str]:
        """Ensure each answer is non-empty and reasonably bounded."""
        cleaned = [" ".join(ans.split()) for ans in value]
        for ans in cleaned:
            if not ans:
                raise ValueError("All 3 verification answers must be provided.")
            if len(ans) > 300:
                raise ValueError("Each answer must be 300 characters or fewer.")
        return cleaned


class DeskConfirmRequest(BaseModel):
    """Security Desk confirmation payload using pickup code and staff passcode."""

    pickup_code: str = Field(min_length=4, max_length=16)
    staff_passcode: str = Field(min_length=4, max_length=100)


class ClaimRecord(BaseModel):
    """Internal claim tracking attempts, questions, and verification outcome."""

    id: str
    match_id: str
    lost_item_id: str
    found_item_id: str
    attempt_count: int = Field(default=0, ge=0, le=3)
    status: ClaimStatus = ClaimStatus.PENDING_QUESTIONS
    questions: list[VerificationQuestion] = Field(default_factory=list)
    last_verdicts: list[QuestionVerdict] = Field(default_factory=list)
    overall_confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    manual_review_flagged: bool = False
    summary_message: str = Field(default="")
    is_demo: bool = False
    demo_expected_answers: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ClaimPublicView(BaseModel):
    """Safe view of a claim shown to the authenticated claimant."""

    id: str
    match_id: str
    lost_item_id: str
    found_item_id: str
    attempt_count: int
    attempts_remaining: int
    status: ClaimStatus
    questions: list[VerificationQuestion]
    last_verdicts: list[QuestionVerdict]
    overall_confidence: float
    manual_review_flagged: bool
    summary_message: str
    is_demo: bool = False
    demo_expected_answers: list[str] = Field(default_factory=list)
    updated_at: datetime
