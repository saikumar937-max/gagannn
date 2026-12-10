"""Shared orchestrator coordinating the 5 agents across report, match, claim, and return."""

from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from uuid import uuid4

from app.agents.demo_service import create_isolated_demo_journey
from app.agents.intake import IntakeAgent, IntakeInput
from app.agents.matching import MatchingAgent, MatchingInput
from app.agents.notification import InAppNotificationChannel, NotificationAgent
from app.agents.recovery import RecoveryCoordinatorAgent, RecoveryInput
from app.agents.verification import (
    VerificationAgent,
    VerificationEvaluateInput,
    VerificationEvaluateOutput,
    VerificationQuestionsInput,
)
from app.agents.workflow_helpers import (
    append_log,
    finalize_approved_claim,
    notify_after_claim_start,
    notify_and_log,
    notify_locked_claim,
    notify_matched_counterpart,
    transition_if_needed,
    update_counterparts_returned,
)
from app.config import MATCH_TIMEOUT_SECONDS, Settings
from app.logging_config import get_logger
from app.models.claim import ClaimRecord
from app.models.enums import ClaimStatus, ItemStatus, NotificationType, ReportType
from app.models.item import ItemCreate, ItemRecord
from app.models.match import MatchRecord
from app.repositories.base import RepositoryBundle
from app.security import generate_management_token, verify_staff_passcode
from app.services.gemini_client import GeminiService

logger = get_logger(__name__)


class StaffPasscodeError(PermissionError):
    """Raised when the Security Desk staff passcode is invalid."""


class AgentOrchestrator:
    """Coordinates Intake, Matching, Verification, Notification, and Recovery agents."""

    def __init__(self, repos: RepositoryBundle, gemini: GeminiService, settings: Settings) -> None:
        self.repos = repos
        self.gemini = gemini
        self.settings = settings
        self.intake_agent = IntakeAgent(gemini=gemini, media=repos.media)
        self.matching_agent = MatchingAgent(items=repos.items, matches=repos.matches)
        self.verification_agent = VerificationAgent(gemini=gemini)
        self.notification_agent = NotificationAgent(
            channels=[InAppNotificationChannel(repos.notifications)]
        )
        self.recovery_agent = RecoveryCoordinatorAgent()
        self._match_executor = ThreadPoolExecutor(max_workers=2)

    def submit_report(
        self,
        payload: ItemCreate,
        raw_image_bytes: bytes | None = None,
        *,
        allow_text_only_found: bool = False,
        is_demo: bool = False,
        run_matching: bool = False,
        match_timeout_seconds: float = MATCH_TIMEOUT_SECONDS,
    ) -> tuple[ItemRecord, str]:
        """Run Intake Agent, persist item, optionally run Matching; returns (item, raw_token)."""
        raw_token, token_hash = generate_management_token(self.settings.token_pepper)
        intake_out = self.intake_agent.run(
            IntakeInput(
                item_id=f"item_{uuid4().hex[:12]}",
                report_type=payload.report_type,
                category=payload.category,
                description=payload.description,
                event_timestamp=payload.event_timestamp,
                location=payload.location,
                contact_name=payload.contact_name,
                contact_email=str(payload.contact_email),
                token_hash=token_hash,
                raw_image_bytes=raw_image_bytes,
                allow_text_only_found=allow_text_only_found,
            )
        )
        saved = self.repos.items.save(intake_out.item.model_copy(update={"is_demo": is_demo}))
        self._log_intake(saved, is_demo)
        if run_matching:
            self.run_matching_with_timeout(saved.id, timeout_seconds=match_timeout_seconds)
            saved = self.repos.items.get(saved.id) or saved
        return saved, raw_token

    def run_matching_with_timeout(
        self, item_id: str, *, timeout_seconds: float = MATCH_TIMEOUT_SECONDS
    ) -> list[MatchRecord]:
        """Run matching synchronously inside the request with a strict timeout."""
        future = self._match_executor.submit(self.run_matching_for_item, item_id)
        try:
            return future.result(timeout=timeout_seconds)
        except FuturesTimeoutError:
            logger.warning(
                "Matching Agent timed out inside create request",
                extra={"extra_data": {"item_id": item_id, "timeout_seconds": timeout_seconds}},
            )
            return []

    def run_matching_for_item(self, item_id: str) -> list[MatchRecord]:
        """Execute Matching Agent, update statuses via Recovery, and notify both parties."""
        source = self.repos.items.get(item_id)
        if source is None:
            return []
        match_out = self.matching_agent.run(MatchingInput(source_item_id=item_id))
        source = append_log(source, match_out.activity_entry)
        if match_out.matches_created:
            source = self._mark_matched_and_notify(source, match_out.matches_created)
            for match in match_out.matches_created:
                notify_matched_counterpart(self, source, match, match_out.activity_entry)
        self.repos.items.save(source)
        return match_out.matches_created

    def start_claim(
        self, lost_item_id: str, match_id: str, *, demo_expected_answers: list[str] | None = None
    ) -> ClaimRecord:
        """Start an ownership claim and generate 3 questions; raises ValueError if missing."""
        lost_item, found_item, match = self._load_match_context(lost_item_id, match_id)
        existing = self.repos.claims.get_by_lost_and_match(lost_item.id, match.id)
        if existing is not None and (
            existing.questions or existing.status == ClaimStatus.LOCKED_MANUAL_REVIEW
        ):
            return existing
        lost_item = transition_if_needed(self, lost_item, ItemStatus.CLAIMED)
        found_item = transition_if_needed(self, found_item, ItemStatus.CLAIMED)
        claim = self._create_claim_record(lost_item, found_item, match.id, demo_expected_answers)
        q_out = self.verification_agent.generate_questions(
            VerificationQuestionsInput(claim=claim, found_item=found_item)
        )
        claim = self.repos.claims.save(q_out.claim)
        lost_item, found_item = notify_after_claim_start(
            self, append_log(lost_item, q_out.activity_entry), found_item, claim, match.id
        )
        self.repos.items.save(lost_item)
        self.repos.items.save(found_item)
        return claim

    def submit_verification_answers(
        self, lost_item_id: str, match_id: str, answers: list[str]
    ) -> ClaimRecord:
        """Atomically evaluate claimant answers; arranges pickup if verified."""
        lost_item, found_item, match = self._load_match_context(lost_item_id, match_id)
        claim = self.repos.claims.get_by_lost_and_match(lost_item.id, match.id)
        if claim is None:
            claim = self.start_claim(lost_item.id, match.id)
            lost_item = self.repos.items.get(lost_item.id) or lost_item
            found_item = self.repos.items.get(found_item.id) or found_item
        if claim.status == ClaimStatus.VERIFIED:
            return claim
        claim, eval_out = self._evaluate_claim_atomically(claim.id, found_item, answers)
        lost_item = append_log(lost_item, eval_out.activity_entry)
        if eval_out.approved:
            lost_item, found_item = finalize_approved_claim(self, lost_item, found_item, match.id)
        elif eval_out.locked:
            lost_item, found_item = notify_locked_claim(self, lost_item, found_item, match.id)
        self.repos.items.save(lost_item)
        self.repos.items.save(found_item)
        return claim

    def confirm_return(self, item_id: str) -> ItemRecord:
        """Mark an item and scheduled counterpart returned; raises ValueError/StateError."""
        item = self.repos.items.get(item_id)
        if item is None:
            raise ValueError(f"Item {item_id} not found.")
        updated = self.recovery_agent.run(
            RecoveryInput(item=item, target_status=ItemStatus.RETURNED)
        ).item
        updated = notify_and_log(
            self,
            updated,
            NotificationType.RETURNED,
            "Item marked as returned",
            "Recovery complete! Thank you for using The Lost & Found Detective.",
        )
        self.repos.items.save(updated)
        update_counterparts_returned(self, updated)
        return updated

    def confirm_return_by_pickup_code(
        self, pickup_code: str, staff_passcode: str
    ) -> list[ItemRecord]:
        """Verify staff passcode and pickup code to mark scheduled items returned."""
        if not verify_staff_passcode(staff_passcode, self.settings.staff_passcode):
            raise StaffPasscodeError("Invalid Security Desk staff passcode.")
        candidates = self.repos.items.find_by_pickup_code(pickup_code)
        scheduled = [i for i in candidates if i.status == ItemStatus.PICKUP_SCHEDULED]
        if not scheduled:
            raise ValueError("No scheduled pickup found for that pickup code.")
        primary = self.confirm_return(scheduled[0].id)
        return [primary, *[r for o in scheduled[1:] if (r := self.repos.items.get(o.id))]]

    def create_demo_journey(self) -> tuple[ItemRecord, str, MatchRecord, ClaimRecord]:
        """Create an isolated fake lost/found pair & claim with sample answers."""
        return create_isolated_demo_journey(self)

    def _evaluate_claim_atomically(
        self, claim_id: str, found_item: ItemRecord, answers: list[str]
    ) -> tuple[ClaimRecord, VerificationEvaluateOutput]:
        holder: list[VerificationEvaluateOutput] = []

        def _step(current: ClaimRecord) -> ClaimRecord:
            out = self.verification_agent.run(
                VerificationEvaluateInput(claim=current, found_item=found_item, answers=answers)
            )
            holder.clear()
            holder.append(out)
            return out.claim

        return self.repos.claims.atomic_update(claim_id, _step), holder[0]

    def _mark_matched_and_notify(
        self, source: ItemRecord, matches: list[MatchRecord]
    ) -> ItemRecord:
        source = transition_if_needed(self, source, ItemStatus.MATCHED)
        top = matches[0]
        return notify_and_log(
            self,
            source,
            NotificationType.POSSIBLE_MATCH,
            f"{len(matches)} possible match(es) found",
            f"Top match ({top.score:.0%}): {top.explanation}. Review to start verification.",
            top.id,
        )

    @staticmethod
    def _create_claim_record(
        lost: ItemRecord, found: ItemRecord, match_id: str, demo_answers: list[str] | None
    ) -> ClaimRecord:
        is_demo = bool(lost.is_demo and found.is_demo and demo_answers is not None)
        return ClaimRecord(
            id=f"clm_{uuid4().hex[:12]}",
            match_id=match_id,
            lost_item_id=lost.id,
            found_item_id=found.id,
            is_demo=is_demo,
            demo_expected_answers=list(demo_answers) if is_demo and demo_answers else [],
        )

    def _load_match_context(
        self, lost_item_id: str, match_id: str
    ) -> tuple[ItemRecord, ItemRecord, MatchRecord]:
        lost = self.repos.items.get(lost_item_id)
        if lost is None or lost.report_type != ReportType.LOST:
            raise ValueError("Lost report not found.")
        match = self.repos.matches.get(match_id)
        if match is None or match.lost_item_id != lost.id:
            raise ValueError("Match not found for this lost report.")
        found = self.repos.items.get(match.found_item_id)
        if found is None:
            raise ValueError("Matched found report not found.")
        return lost, found, match

    @staticmethod
    def _log_intake(saved_item: ItemRecord, is_demo: bool) -> None:
        logger.info(
            "Intake Agent completed report ingestion",
            extra={
                "extra_data": {
                    "item_id": saved_item.id,
                    "report_type": saved_item.report_type.value,
                    "category": saved_item.category.value,
                    "id_redacted": saved_item.is_id_redacted,
                    "is_demo": is_demo,
                }
            },
        )
