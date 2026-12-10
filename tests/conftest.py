"""Shared pytest fixtures with mocked Gemini client and isolated in-memory repositories."""

from io import BytesIO
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config import Settings
from app.main import create_app
from app.models.claim import QuestionVerdict, VerificationQuestion
from app.models.enums import ItemCategory
from app.repositories import (
    InMemoryClaimRepository,
    InMemoryItemRepository,
    InMemoryMatchRepository,
    InMemoryMediaStorage,
    InMemoryNotificationRepository,
    RepositoryBundle,
)
from app.services.gemini_client import (
    GeminiEvaluationSchema,
    GeminiIntakeSchema,
    GeminiQuestionsSchema,
)


class _FakeModelsAPI:
    """Mocked google-genai client.models supporting generate_content and embed_content."""

    def generate_content(self, *, model: str, contents: Any, config: Any) -> Any:
        schema = getattr(config, "response_schema", None)
        text_blob = str(contents)

        if schema is GeminiIntakeSchema:
            is_id = "id card" in text_blob.lower() or '"ID Card"' in text_blob
            cat = ItemCategory.ID_CARD if is_id else ItemCategory.WALLET_PURSE
            if "bottle" in text_blob.lower():
                cat = ItemCategory.BOTTLES
            parsed = GeminiIntakeSchema(
                category=cat,
                sub_type=cat.value.lower(),
                colours=["brown"] if "brown" in text_blob.lower() else ["blue"],
                brand="Fossil" if "fossil" in text_blob.lower() else "",
                material="leather" if "leather" in text_blob.lower() else "",
                distinguishing_marks=["scuff"],
                visible_text=[],
                normalized_description=f"{cat.value}: mocked structured summary",
                contains_personal_id=is_id,
                private_hidden_marks=["tiny scratch"],
                private_contents=["blue metro card"],
                private_engraved_or_inside_details="Initials AR inside flap",
                private_verification_facts=["blue metro card", "initials AR inside flap"],
            )
            return SimpleNamespace(parsed=parsed, text=parsed.model_dump_json())

        if schema is GeminiQuestionsSchema:
            parsed = GeminiQuestionsSchema(
                questions=[
                    VerificationQuestion(index=1, prompt="What card is inside the item?"),
                    VerificationQuestion(index=2, prompt="What initials appear on the inside?"),
                    VerificationQuestion(index=3, prompt="Describe any hidden mark inside."),
                ]
            )
            return SimpleNamespace(parsed=parsed, text=parsed.model_dump_json())

        if schema is GeminiEvaluationSchema:
            import json

            raw = text_blob.removeprefix("<verification_data>").removesuffix("</verification_data>")
            data = json.loads(raw)
            answers_text = " ".join(
                str(pair.get("claimant_answer", "")) for pair in data.get("qa_pairs", [])
            ).lower()
            matched_metro = "metro" in answers_text
            matched_initials = "ar" in answers_text or "initials" in answers_text
            passed = matched_metro and matched_initials
            verdicts = [
                QuestionVerdict(
                    index=1,
                    passed=matched_metro,
                    confidence=0.95 if matched_metro else 0.1,
                    reason="Matched metro card" if matched_metro else "Did not match contents",
                ),
                QuestionVerdict(
                    index=2,
                    passed=matched_initials,
                    confidence=0.95 if matched_initials else 0.1,
                    reason="Matched initials" if matched_initials else "Did not match initials",
                ),
                QuestionVerdict(
                    index=3,
                    passed=passed,
                    confidence=0.90 if passed else 0.2,
                    reason="Consistent details" if passed else "Not enough detail",
                ),
            ]
            parsed = GeminiEvaluationSchema(
                verdicts=verdicts,
                overall_confidence=0.92 if passed else 0.15,
                summary="Mocked Gemini verification evaluation complete.",
            )
            return SimpleNamespace(parsed=parsed, text=parsed.model_dump_json())

        raise AssertionError(f"Unexpected schema requested: {schema}")

    def embed_content(self, *, model: str, contents: str) -> Any:
        vec = [0.8, 0.5, 0.2, 0.1]
        return SimpleNamespace(embeddings=[SimpleNamespace(values=vec)])


class FakeGeminiClient:
    """Drop-in offline mock for google.genai.Client."""

    def __init__(self) -> None:
        self.models = _FakeModelsAPI()


def make_test_jpeg(color: tuple[int, int, int] = (40, 80, 140)) -> bytes:
    """Generate minimal in-memory JPEG bytes for upload tests."""
    buf = BytesIO()
    Image.new("RGB", (100, 80), color=color).save(buf, format="JPEG")
    return buf.getvalue()


@pytest.fixture()
def client() -> TestClient:
    """Provide an isolated FastAPI TestClient with seeded data and mocked Gemini."""
    settings = Settings(
        app_env="testing",
        storage_backend="memory",
        gemini_api_key="",
        use_vertex_ai=False,
        token_pepper="test-pepper-secret",
        staff_passcode="test-staff-passcode",
    )
    repos = RepositoryBundle(
        items=InMemoryItemRepository(),
        matches=InMemoryMatchRepository(),
        claims=InMemoryClaimRepository(),
        notifications=InMemoryNotificationRepository(),
        media=InMemoryMediaStorage(),
    )
    app = create_app(
        settings=settings,
        repos=repos,
        gemini_client=FakeGeminiClient(),
        seed_on_startup=True,
    )
    with TestClient(app) as test_client:
        yield test_client
