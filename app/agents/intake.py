"""Intake Agent: multimodal extraction, ID redaction, public/private split, and embedding."""

from datetime import UTC, datetime

from pydantic import BaseModel

from app.agents.base import BaseAgent, build_activity_entry
from app.models.agent_log import AgentActivityEntry
from app.models.enums import CampusLocation, ItemCategory, ItemStatus, ReportType
from app.models.item import ExtractedAttributes, ItemRecord, PrivateDetails, ensure_utc
from app.repositories.base import MediaStorage
from app.services.gemini_client import GeminiService
from app.services.image_service import ImageValidationError, ProcessedImage, process_uploaded_image


class IntakeInput(BaseModel):
    """Typed input passed to the Intake Agent."""

    item_id: str
    report_type: ReportType
    category: ItemCategory
    description: str
    event_timestamp: datetime
    location: CampusLocation
    contact_name: str
    contact_email: str
    token_hash: str
    raw_image_bytes: bytes | None = None
    allow_text_only_found: bool = False


class IntakeOutput(BaseModel):
    """Typed output produced by the Intake Agent."""

    item: ItemRecord
    activity_entry: AgentActivityEntry
    used_live_ai: bool


class IntakeAgent(BaseAgent[IntakeInput, IntakeOutput]):
    """Extracts structured attributes, protects IDs, splits private details, and embeds once."""

    name = "Intake Agent"

    def __init__(self, gemini: GeminiService, media: MediaStorage) -> None:
        self.gemini = gemini
        self.media = media

    def run(self, payload: IntakeInput) -> IntakeOutput:
        """Process a report into a redacted ItemRecord; raises ImageValidationError if invalid."""
        processed = self._validate_and_process_image(payload)
        public_attrs, extracted_private, used_live_ai = self.gemini.extract_intake_details(
            report_type=payload.report_type.value,
            category=payload.category,
            description=payload.description,
            image_bytes=processed.clean_bytes if processed else None,
            image_mime=processed.mime_type if processed else None,
        )
        private_details = (
            extracted_private if payload.report_type == ReportType.FOUND else PrivateDetails()
        )
        pub_key, orig_key, is_redacted = self._store_images(
            payload.item_id, processed, public_attrs.contains_personal_id
        )
        embedding = self.gemini.embed_text(public_attrs.normalized_description)
        summary = self._build_summary(
            payload.report_type, public_attrs, private_details, is_redacted, used_live_ai
        )
        entry = build_activity_entry(self.name, "intake_analyzed", summary)
        record = self._build_record(
            payload, public_attrs, private_details, embedding, pub_key, orig_key, is_redacted, entry
        )
        return IntakeOutput(item=record, activity_entry=entry, used_live_ai=used_live_ai)

    @staticmethod
    def _validate_and_process_image(payload: IntakeInput) -> ProcessedImage | None:
        """Require photo on found reports and sanitize uploaded bytes."""
        if (
            payload.report_type == ReportType.FOUND
            and payload.raw_image_bytes is None
            and not payload.allow_text_only_found
        ):
            raise ImageValidationError("A photo is required when submitting a found item report.")
        if payload.raw_image_bytes is None:
            return None
        return process_uploaded_image(payload.raw_image_bytes)

    def _store_images(
        self,
        item_id: str,
        processed: ProcessedImage | None,
        contains_personal_id: bool,
    ) -> tuple[str | None, str | None, bool]:
        """Store original privately and blurred/clean thumbnail publicly."""
        if processed is None:
            return None, None, False
        orig_key = f"private/{item_id}/original.jpg"
        pub_key = f"public/{item_id}/thumb.jpg"
        self.media.put_bytes(orig_key, processed.clean_bytes, content_type=processed.mime_type)
        pub_bytes = processed.blurred_bytes if contains_personal_id else processed.clean_bytes
        self.media.put_bytes(pub_key, pub_bytes, content_type=processed.mime_type)
        return pub_key, orig_key, contains_personal_id

    @staticmethod
    def _build_summary(
        report_type: ReportType,
        public_attrs: ExtractedAttributes,
        private_details: PrivateDetails,
        is_redacted: bool,
        used_live_ai: bool,
    ) -> str:
        """Format plain-language Intake Agent timeline entry."""
        parts = [f"detected category {public_attrs.category.value}"]
        if public_attrs.colours:
            parts.append(f"colour {', '.join(public_attrs.colours[:2])}")
        if public_attrs.brand:
            parts.append(f"brand {public_attrs.brand}")
        if is_redacted:
            parts.append("personal ID detected (blurred public thumbnail saved)")
        if report_type == ReportType.FOUND and private_details.verification_facts:
            parts.append("isolated private verification details")
        mode_tag = "Gemini multimodal" if used_live_ai else "rule-based fallback"
        return f"{', '.join(parts)} [{mode_tag}]"

    @staticmethod
    def _build_record(
        payload: IntakeInput,
        public_attrs: ExtractedAttributes,
        private_details: PrivateDetails,
        embedding: list[float],
        pub_key: str | None,
        orig_key: str | None,
        is_redacted: bool,
        entry: AgentActivityEntry,
    ) -> ItemRecord:
        """Assemble immutable ItemRecord with timestamps and initial log."""
        now = datetime.now(UTC)
        return ItemRecord(
            id=payload.item_id,
            report_type=payload.report_type,
            category=public_attrs.category,
            raw_description=payload.description,
            event_timestamp=ensure_utc(payload.event_timestamp),
            location=payload.location,
            contact_name=payload.contact_name,
            contact_email=payload.contact_email,
            token_hash=payload.token_hash,
            status=ItemStatus.REPORTED,
            public_attributes=public_attrs,
            private_details=private_details,
            embedding=embedding,
            public_image_key=pub_key,
            original_image_key=orig_key,
            is_id_redacted=is_redacted,
            agent_log=[entry],
            created_at=now,
            updated_at=now,
        )
