"""Feedback validation, outcome persistence, and Hindsight memory synchronization."""

from __future__ import annotations

from app.core.exceptions import AuthorizationError, NotFoundError
from app.core.logging import get_logger
from app.core.security import AuthenticatedActor
from app.database.connection import DatabaseManager
from app.database.repositories import (
    AuditRepository,
    ConversationRepository,
    CustomerRepository,
    IssueAndFeedbackRepository,
    KnowledgeRepository,
    new_id,
)
from app.memory.memory import HindsightMemoryClient, get_memory_client
from app.memory.models import EvidenceSource, MemoryCategory, OutcomeStatus
from app.memory.retention import MemoryRetentionService
from app.realtime.event_bus import get_event_bus
from app.resolution_dna.history_tracker import TroubleshootingHistoryTracker
from app.schemas.feedback import FeedbackSubmitRequest, FeedbackSubmitResponse

logger = get_logger("services.feedback")

_OUTCOME_TO_CATEGORY = {
    OutcomeStatus.SUCCESSFUL: MemoryCategory.CONFIRMED_SUCCESS,
    OutcomeStatus.FAILED: MemoryCategory.CONFIRMED_FAILURE,
    OutcomeStatus.ATTEMPTED: MemoryCategory.CONFIRMED_ATTEMPT,
    OutcomeStatus.PARTIALLY_SUCCESSFUL: MemoryCategory.CONFIRMED_ATTEMPT,
    OutcomeStatus.TEMPORARILY_SUCCESSFUL: MemoryCategory.CONFIRMED_ATTEMPT,
    OutcomeStatus.NOT_TRIED: MemoryCategory.PREVIOUS_CONVERSATION,
    OutcomeStatus.NEEDS_MORE_HELP: MemoryCategory.UNRESOLVED_PROBLEM,
}

_OUTCOME_TO_ISSUE_STATUS = {
    "successful": "resolved",
    "failed": "unresolved",
    "attempted": "in_progress",
    "partially_successful": "in_progress",
    "temporarily_successful": "in_progress",
    "not_tried": "open",
    "needs_more_help": "unresolved",
}

_OUTCOME_TO_CONVERSATION_STATUS = {
    "successful": "resolved",
    "failed": "needs_feedback",
    "attempted": "open",
    "partially_successful": "needs_feedback",
    "temporarily_successful": "needs_feedback",
    "not_tried": "open",
    "needs_more_help": "escalated",
}


class FeedbackService:
    def __init__(
        self,
        db: DatabaseManager,
        memory_client: HindsightMemoryClient | None = None,
    ):
        self.db = db
        self.memory_client = memory_client or get_memory_client()
        self.retention = MemoryRetentionService(self.memory_client)
        self.conversations = ConversationRepository(db)
        self.customers = CustomerRepository(db)
        self.issues = IssueAndFeedbackRepository(db)
        self.knowledge = KnowledgeRepository(db)
        self.audit = AuditRepository(db)
        self.dna_tracker = TroubleshootingHistoryTracker(db)

    def _validate_and_check_duplicate(
        self,
        actor: AuthenticatedActor,
        payload: FeedbackSubmitRequest,
    ) -> tuple[dict, dict, dict, FeedbackSubmitResponse | None]:
        rec = self.issues.get_recommendation(payload.recommendation_id)
        if rec is None:
            raise NotFoundError("Recommendation not found")

        if actor.role != "admin":
            if not actor.customer_id or not actor.bank_id:
                raise AuthorizationError("Authenticated customer profile is required")
            if rec["customer_id"] != actor.customer_id:
                raise AuthorizationError("Cannot submit feedback for another customer's recommendation")

        target_profile = self.customers.get_by_id(rec["customer_id"])
        if target_profile is None:
            raise NotFoundError("Customer profile not found")

        if payload.idempotency_key:
            dup = self.issues.find_feedback_by_idempotency(payload.idempotency_key)
            if dup is not None:
                return rec, target_profile, {}, FeedbackSubmitResponse(
                    feedback_id=dup["id"],
                    recommendation_id=rec["id"],
                    issue_id=rec["issue_id"],
                    conversation_id=rec["conversation_id"],
                    outcome=dup["outcome"],
                    issue_status=_OUTCOME_TO_ISSUE_STATUS[dup["outcome"]],
                    conversation_status=_OUTCOME_TO_CONVERSATION_STATUS[dup["outcome"]],
                    memory_persisted=True,
                    duplicate_ignored=True,
                    message="Duplicate feedback submission ignored.",
                )

        existing_same = self.issues.find_existing_feedback(rec["id"], payload.outcome)
        if existing_same is not None:
            return rec, target_profile, {}, FeedbackSubmitResponse(
                feedback_id=existing_same["id"],
                recommendation_id=rec["id"],
                issue_id=rec["issue_id"],
                conversation_id=rec["conversation_id"],
                outcome=existing_same["outcome"],
                issue_status=_OUTCOME_TO_ISSUE_STATUS[existing_same["outcome"]],
                conversation_status=_OUTCOME_TO_CONVERSATION_STATUS[existing_same["outcome"]],
                memory_persisted=True,
                duplicate_ignored=True,
                message="Feedback for this outcome was already recorded.",
            )

        issue = self.db.fetch_one("SELECT * FROM issues WHERE id = ?", (rec["issue_id"],)) or {
            "id": rec["issue_id"],
            "title": "Support issue",
            "category": "general_inquiry",
        }
        return rec, target_profile, issue, None

    def _build_memory_content(
        self,
        *,
        profile: dict,
        rec: dict,
        issue: dict,
        payload: FeedbackSubmitRequest,
    ) -> str:
        outcome_status = OutcomeStatus(payload.outcome)
        return self.retention.format_feedback_memory(
            customer_label=profile["full_name"],
            customer_id=profile["id"],
            conversation_id=rec["conversation_id"],
            issue_id=rec["issue_id"],
            recommendation_id=rec["id"],
            issue=issue.get("title") or "Support issue",
            solution=rec["recommended_action"],
            outcome_status=outcome_status,
            customer_statement=payload.customer_statement,
            timestamp=self.retention._now_iso(),
        )

    def _persist_db_feedback(
        self,
        *,
        actor: AuthenticatedActor,
        profile: dict,
        rec: dict,
        payload: FeedbackSubmitRequest,
    ) -> FeedbackSubmitResponse:
        feedback_id = new_id("fb")
        self.issues.record_feedback_and_outcome(
            feedback_id=feedback_id,
            recommendation_id=rec["id"],
            conversation_id=rec["conversation_id"],
            issue_id=rec["issue_id"],
            customer_id=profile["id"],
            solution_text=rec["recommended_action"],
            outcome=payload.outcome,
            customer_statement=payload.customer_statement,
            idempotency_key=payload.idempotency_key,
        )
        issue_status = _OUTCOME_TO_ISSUE_STATUS[payload.outcome]
        conv_status = _OUTCOME_TO_CONVERSATION_STATUS[payload.outcome]
        self.issues.update_issue_status(rec["issue_id"], issue_status)
        self.conversations.update_status(rec["conversation_id"], conv_status)
        self.dna_tracker.update_from_feedback(
            recommendation_id=rec["id"],
            feedback_outcome=payload.outcome,
            customer_statement=payload.customer_statement,
        )
        if payload.outcome == "successful":
            try:
                issue_row = self.db.fetch_one(
                    "SELECT title, category FROM issues WHERE id = ?",
                    (rec["issue_id"],),
                ) or {}
                issue_title = str(issue_row.get("title") or "Resolved Support Pattern")
                issue_cat = str(issue_row.get("category") or "general_inquiry")
                summary_text = (
                    f"{issue_title}: Verified resolution - {rec['recommended_action']}"
                    + (f" ({payload.customer_statement})" if payload.customer_statement else "")
                )
                self.knowledge.learn_from_resolution(
                    title=issue_title,
                    category=issue_cat,
                    summary=summary_text,
                    steps=[str(rec["recommended_action"])],
                    symptom_keywords=[
                        issue_cat,
                        *[w for w in issue_title.lower().split() if len(w) >= 3][:6],
                    ],
                    product_version="Verified Resolution",
                    increment_verified=True,
                )
            except Exception as exc:
                logger.warning(
                    "Auto-learning KB from successful feedback skipped",
                    extra={"extra_fields": {"recommendation_id": rec["id"], "error": str(exc)}},
                )
        get_event_bus().publish(
            event_type="resolution.updated",
            customer_id=profile["id"],
            conversation_id=rec["conversation_id"],
            data={
                "recommendation_id": rec["id"],
                "issue_id": rec["issue_id"],
                "outcome": payload.outcome,
                "issue_status": issue_status,
            },
            db=self.db,
        )
        self.audit.log_event(
            event_type="feedback.recorded",
            resource_type="recommendation",
            resource_id=rec["id"],
            actor_user_id=actor.user_id,
            customer_id=profile["id"],
            detail={"outcome": payload.outcome, "issue_status": issue_status},
        )
        return FeedbackSubmitResponse(
            feedback_id=feedback_id,
            recommendation_id=rec["id"],
            issue_id=rec["issue_id"],
            conversation_id=rec["conversation_id"],
            outcome=payload.outcome,
            issue_status=issue_status,
            conversation_status=conv_status,
            memory_persisted=True,
            duplicate_ignored=False,
            message=f"Verified feedback recorded ({payload.outcome}).",
        )

    async def asubmit_feedback(
        self,
        actor: AuthenticatedActor,
        payload: FeedbackSubmitRequest,
    ) -> FeedbackSubmitResponse:
        rec, profile, issue, duplicate_resp = self._validate_and_check_duplicate(actor, payload)
        if duplicate_resp is not None:
            return duplicate_resp

        outcome_status = OutcomeStatus(payload.outcome)
        content = self._build_memory_content(profile=profile, rec=rec, issue=issue, payload=payload)

        await self.retention.aretain_memory(
            bank_id=profile["bank_id"],
            customer_name=profile["full_name"],
            customer_id=profile["id"],
            content=content,
            category=_OUTCOME_TO_CATEGORY[outcome_status],
            outcome_status=outcome_status,
            evidence_source=EvidenceSource.CUSTOMER_FEEDBACK,
            issue_id=rec["issue_id"],
            conversation_id=rec["conversation_id"],
            recommendation_id=rec["id"],
            issue_category=issue.get("category"),
            allow_duplicate=False,
        )
        return self._persist_db_feedback(actor=actor, profile=profile, rec=rec, payload=payload)

    def submit_feedback_sync(
        self,
        actor: AuthenticatedActor,
        payload: FeedbackSubmitRequest,
    ) -> FeedbackSubmitResponse:
        rec, profile, issue, duplicate_resp = self._validate_and_check_duplicate(actor, payload)
        if duplicate_resp is not None:
            return duplicate_resp

        outcome_status = OutcomeStatus(payload.outcome)
        content = self._build_memory_content(profile=profile, rec=rec, issue=issue, payload=payload)

        self.retention.retain_memory_sync(
            bank_id=profile["bank_id"],
            customer_name=profile["full_name"],
            customer_id=profile["id"],
            content=content,
            category=_OUTCOME_TO_CATEGORY[outcome_status],
            outcome_status=outcome_status,
            evidence_source=EvidenceSource.CUSTOMER_FEEDBACK,
            issue_id=rec["issue_id"],
            conversation_id=rec["conversation_id"],
            recommendation_id=rec["id"],
            issue_category=issue.get("category"),
            allow_duplicate=False,
        )
        return self._persist_db_feedback(actor=actor, profile=profile, rec=rec, payload=payload)
