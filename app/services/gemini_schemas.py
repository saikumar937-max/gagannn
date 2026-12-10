"""Pydantic response schemas and error types for Google Gemini structured outputs."""

from pydantic import BaseModel, Field

from app.logging_config import get_logger
from app.models.claim import QuestionVerdict, VerificationQuestion
from app.models.enums import ItemCategory
from app.models.item import ExtractedAttributes, PrivateDetails

logger = get_logger(__name__)


class GeminiModelError(RuntimeError):
    """Raised when Gemini rejects a model ID (HTTP 404 retired model) or misconfiguration."""


def is_fatal_model_error(exc: Exception) -> bool:
    """Return True when an exception indicates a retired/missing model ID (404/400)."""
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if code in (400, 404):
        return True
    msg = str(exc).lower()
    return any(tok in msg for tok in ("404", "not_found", "not found", "retired", "deprecated"))


def raise_if_fatal_model_error(exc: Exception, model_name: str, operation: str) -> None:
    """Log CRITICAL and raise GeminiModelError on retired/missing model IDs (404/400)."""
    if not is_fatal_model_error(exc):
        return
    logger.critical(
        f"Gemini model ID error during {operation}",
        extra={"extra_data": {"model": model_name, "error": str(exc)}},
    )
    raise GeminiModelError(
        f"Gemini model '{model_name}' returned fatal error during {operation}: {exc}"
    ) from exc


class GeminiIntakeSchema(BaseModel):
    """Structured JSON schema returned by Gemini for Intake Agent extraction."""

    category: ItemCategory
    sub_type: str = Field(default="item", max_length=80)
    colours: list[str] = Field(default_factory=list, max_length=6)
    brand: str = Field(default="", max_length=80)
    material: str = Field(default="", max_length=80)
    distinguishing_marks: list[str] = Field(default_factory=list, max_length=8)
    visible_text: list[str] = Field(default_factory=list, max_length=8)
    normalized_description: str = Field(max_length=500)
    contains_personal_id: bool = False
    private_hidden_marks: list[str] = Field(default_factory=list, max_length=8)
    private_contents: list[str] = Field(default_factory=list, max_length=8)
    private_engraved_or_inside_details: str = Field(default="", max_length=250)
    private_verification_facts: list[str] = Field(default_factory=list, max_length=8)


class GeminiQuestionsSchema(BaseModel):
    """Structured JSON schema for 3 non-revealing verification questions."""

    questions: list[VerificationQuestion] = Field(min_length=3, max_length=3)


class GeminiEvaluationSchema(BaseModel):
    """Structured JSON schema for per-question verdicts and overall confidence."""

    verdicts: list[QuestionVerdict] = Field(min_length=3, max_length=3)
    overall_confidence: float = Field(ge=0.0, le=1.0)
    summary: str = Field(max_length=300)


def to_intake_models(
    parsed: GeminiIntakeSchema, category: ItemCategory
) -> tuple[ExtractedAttributes, PrivateDetails, bool]:
    """Convert GeminiIntakeSchema into domain (public_attributes, private_details, True)."""
    public_attrs = ExtractedAttributes(
        category=parsed.category,
        sub_type=parsed.sub_type,
        colours=[c.lower() for c in parsed.colours],
        brand=parsed.brand,
        material=parsed.material,
        distinguishing_marks=parsed.distinguishing_marks,
        visible_text=parsed.visible_text,
        normalized_description=parsed.normalized_description,
        contains_personal_id=parsed.contains_personal_id or category == ItemCategory.ID_CARD,
    )
    private_details = PrivateDetails(
        hidden_marks=parsed.private_hidden_marks,
        contents=parsed.private_contents,
        engraved_or_inside_details=parsed.private_engraved_or_inside_details,
        verification_facts=parsed.private_verification_facts,
    )
    return public_attrs, private_details, True
