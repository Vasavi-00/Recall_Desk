"""Resolution DNA Memory Manager unifying relational DB, Hindsight memory, and intelligence engines."""

from __future__ import annotations

import json
import time
from typing import Any, List, Optional

from app.core.logging import get_logger
from app.database.connection import DatabaseManager
from app.database.repositories import (
    AuditRepository,
    ConversationRepository,
    CustomerRepository,
    IssueAndFeedbackRepository,
    ResolutionDNARepository,
    new_id,
)
from app.memory.memory import HindsightMemoryClient, get_memory_client, resolve_bank_id
from app.memory.models import EvidenceSource, MemoryCategory, OutcomeStatus, RetrievedMemoryContext
from app.memory.reflection import MemoryReflectionService
from app.memory.retention import MemoryRetentionService
from app.memory.retrieval import MemoryRetrievalService
from app.resolution_dna.fingerprinter import IssueFingerprinter
from app.resolution_dna.history_tracker import TroubleshootingHistoryTracker
from app.resolution_dna.models import (
    AttemptOutcomeState,
    FailurePatternReport,
    IssueFingerprint,
    IssueHistorySummary,
    IssueLinkView,
    NextBestActionRecommendation,
    RecurrenceClassification,
    ResolutionDNAAnalysis,
    ResolutionDNADashboardResponse,
)
from app.resolution_dna.patterns import FailurePatternAnalyzer
from app.resolution_dna.recommender import NextBestActionRecommender
from app.resolution_dna.recurrence import RecurrenceDetector, _row_to_fingerprint

logger = get_logger("resolution_dna.manager")


class ResolutionDNAManager:
    """Coordinates Fingerprinting, Recurrence, Pattern Analysis, Recommender, DB, and Hindsight."""

    def __init__(
        self,
        db: DatabaseManager,
        memory_client: HindsightMemoryClient | None = None,
    ):
        self.db = db
        self.dna_repo = ResolutionDNARepository(db)
        self.issue_repo = IssueAndFeedbackRepository(db)
        self.customer_repo = CustomerRepository(db)
        self.conv_repo = ConversationRepository(db)
        self.audit_repo = AuditRepository(db)

        self.memory_client = memory_client or get_memory_client()
        self.retrieval = MemoryRetrievalService(self.memory_client)
        self.retention = MemoryRetentionService(self.memory_client)
        self.reflection = MemoryReflectionService(self.memory_client)

        self.fingerprinter = IssueFingerprinter()
        self.history_tracker = TroubleshootingHistoryTracker(db)
        self.recurrence_detector = RecurrenceDetector(db, self.fingerprinter)
        self.pattern_analyzer = FailurePatternAnalyzer()
        self.recommender = NextBestActionRecommender()

    def _analyze_with_context(
        self,
        *,
        t0: float,
        customer_id: str,
        message: str,
        issue_id: str,
        conversation_id: str,
        stored_environment: dict[str, str] | None,
        has_prior_turns_in_conversation: bool,
        memory_context: RetrievedMemoryContext,
        persist: bool,
    ) -> ResolutionDNAAnalysis:
        fingerprint = self.fingerprinter.extract_fingerprint(
            message,
            stored_environment=stored_environment,
            issue_id=issue_id,
            conversation_id=conversation_id,
        )
        cls_res = self.fingerprinter._classifier.classify(message)

        recurrence = self.recurrence_detector.detect_recurrence(
            customer_id=customer_id,
            current_fingerprint=fingerprint,
            current_issue_id=issue_id,
            current_conversation_id=conversation_id,
            has_prior_turns_in_conversation=has_prior_turns_in_conversation,
            is_followup=(cls_res.intent == "followup"),
        )
        fingerprint.occurrence_count = recurrence.occurrence_count

        # When a previously resolved issue returns, explicitly reopen/link and flag relapse!
        if persist:
            fp_row = self.dna_repo.upsert_fingerprint(
                fingerprint_id=new_id("fp"),
                customer_id=customer_id,
                issue_id=issue_id,
                conversation_id=conversation_id,
                issue_category=fingerprint.issue_category,
                primary_issue=fingerprint.primary_issue,
                product_app=fingerprint.product_app,
                symptoms=fingerprint.symptoms,
                error_codes=fingerprint.error_codes,
                environment=fingerprint.environment,
                trigger_condition=fingerprint.trigger_condition,
                frequency=fingerprint.frequency,
                severity=fingerprint.severity,
                fingerprint_hash=fingerprint.fingerprint_hash,
            )
            fingerprint.fingerprint_id = fp_row["id"]
            fingerprint.first_seen_at = fp_row["first_seen_at"]
            fingerprint.last_seen_at = fp_row["last_seen_at"]

            if recurrence.matched_issue_id and recurrence.classification != RecurrenceClassification.NEW_ISSUE:
                self.dna_repo.upsert_issue_link(
                    link_id=new_id("lnk"),
                    customer_id=customer_id,
                    source_issue_id=issue_id,
                    target_issue_id=recurrence.matched_issue_id,
                    classification=recurrence.classification.value,
                    confidence=recurrence.confidence,
                    evidence=recurrence.evidence,
                )

            if recurrence.classification == RecurrenceClassification.RESOLVED_ISSUE_RETURNED and recurrence.matched_issue_id:
                relapse_note = f"Returned in ticket {conversation_id}: {message[:180]}"
                self.history_tracker.mark_issue_relapsed(
                    customer_id=customer_id,
                    prior_issue_id=recurrence.matched_issue_id,
                    note=relapse_note,
                )
                if recurrence.should_reopen_issue:
                    self.issue_repo.update_issue_status(recurrence.matched_issue_id, "unresolved")
                    self.audit_repo.log_event(
                        event_type="resolution_dna.issue_reopened",
                        resource_type="issue",
                        resource_id=recurrence.matched_issue_id,
                        customer_id=customer_id,
                        detail={
                            "new_issue_id": issue_id,
                            "classification": recurrence.classification.value,
                            "confidence": recurrence.confidence,
                        },
                    )

        all_attempts = self.history_tracker.get_customer_attempts(customer_id)
        all_fps = [_row_to_fingerprint(r) for r in self.dna_repo.list_fingerprints_for_customer(customer_id)]
        patterns = self.pattern_analyzer.analyze(
            current_fingerprint=fingerprint,
            recurrence=recurrence,
            attempts=all_attempts,
            all_fingerprints=all_fps,
            memory_context=memory_context,
        )

        if persist:
            for insight in [*patterns.confirmed_facts, *patterns.supported_patterns, *patterns.hypotheses]:
                self.dna_repo.upsert_pattern(
                    pattern_id=new_id("pat"),
                    customer_id=customer_id,
                    fingerprint_hash=fingerprint.fingerprint_hash,
                    pattern_type=insight.pattern_type,
                    epistemic_status=insight.epistemic_status.value,
                    summary=insight.summary,
                    evidence=insight.evidence,
                    occurrence_count=insight.occurrence_count,
                )

        next_action = self.recommender.recommend(
            fingerprint=fingerprint,
            recurrence=recurrence,
            patterns=patterns,
        )

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return ResolutionDNAAnalysis(
            customer_id=customer_id,
            fingerprint=fingerprint,
            recurrence=recurrence,
            patterns=patterns,
            next_best_action=next_action,
            prior_attempts=all_attempts[:25],
            memory_available=memory_context.available,
            retrieval_latency_ms=latency_ms,
        )

    def analyze_issue_turn(
        self,
        *,
        customer_id: str,
        customer_name: str,
        bank_id: str,
        message: str,
        issue_id: str,
        conversation_id: str,
        stored_environment: dict[str, str] | None = None,
        has_prior_turns_in_conversation: bool = False,
        memory_context: RetrievedMemoryContext | None = None,
        persist: bool = True,
    ) -> ResolutionDNAAnalysis:
        t0 = time.perf_counter()
        if memory_context is None:
            memory_context = self.retrieval.retrieve_context_sync(
                bank_id=resolve_bank_id(bank_id=bank_id, customer_name=customer_name),
                customer_name=customer_name,
                customer_id=customer_id,
                query=message,
            )
        return self._analyze_with_context(
            t0=t0,
            customer_id=customer_id,
            message=message,
            issue_id=issue_id,
            conversation_id=conversation_id,
            stored_environment=stored_environment,
            has_prior_turns_in_conversation=has_prior_turns_in_conversation,
            memory_context=memory_context,
            persist=persist,
        )

    async def aanalyze_issue_turn(
        self,
        *,
        customer_id: str,
        customer_name: str,
        bank_id: str,
        message: str,
        issue_id: str,
        conversation_id: str,
        stored_environment: dict[str, str] | None = None,
        has_prior_turns_in_conversation: bool = False,
        memory_context: RetrievedMemoryContext | None = None,
        persist: bool = True,
    ) -> ResolutionDNAAnalysis:
        t0 = time.perf_counter()
        if memory_context is None:
            memory_context = await self.retrieval.aretrieve_context(
                bank_id=resolve_bank_id(bank_id=bank_id, customer_name=customer_name),
                customer_name=customer_name,
                customer_id=customer_id,
                query=message,
            )
        return self._analyze_with_context(
            t0=t0,
            customer_id=customer_id,
            message=message,
            issue_id=issue_id,
            conversation_id=conversation_id,
            stored_environment=stored_environment,
            has_prior_turns_in_conversation=has_prior_turns_in_conversation,
            memory_context=memory_context,
            persist=persist,
        )

    def _prepare_dna_attempt(
        self,
        *,
        analysis: ResolutionDNAAnalysis,
        customer_id: str,
        customer_name: str,
        issue_id: str,
        conversation_id: str,
        recommendation_id: str,
        recommended_action: str,
        idempotency_key: str | None = None,
    ) -> str | None:
        nba = analysis.next_best_action
        _, duplicate = self.history_tracker.record_suggested_attempt(
            customer_id=customer_id,
            issue_id=issue_id,
            ticket_id=conversation_id,
            recommendation_id=recommendation_id,
            fingerprint_id=analysis.fingerprint.fingerprint_id,
            proposed_solution=recommended_action,
            environment=analysis.fingerprint.environment,
            expected_outcome=nba.expected_information,
            evidence=nba.supporting_evidence,
            confidence=nba.confidence,
            risk_level=nba.risk_level,
            requires_confirmation=nba.requires_confirmation,
            idempotency_key=idempotency_key or f"rec:{recommendation_id}",
        )
        if duplicate:
            return None
        return (
            f"RESOLUTION DNA ATTEMPT | CUSTOMER: {customer_name} | "
            f"ISSUE: {analysis.fingerprint.primary_issue} ({analysis.recurrence.classification.value}) | "
            f"PROPOSED: {recommended_action} | CONFIDENCE: {nba.confidence:.2f} | "
            f"STATUS: suggested"
        )

    def record_turn_attempt(
        self,
        *,
        analysis: ResolutionDNAAnalysis,
        customer_id: str,
        customer_name: str,
        bank_id: str,
        issue_id: str,
        conversation_id: str,
        recommendation_id: str,
        recommended_action: str,
        idempotency_key: str | None = None,
    ) -> None:
        content = self._prepare_dna_attempt(
            analysis=analysis,
            customer_id=customer_id,
            customer_name=customer_name,
            issue_id=issue_id,
            conversation_id=conversation_id,
            recommendation_id=recommendation_id,
            recommended_action=recommended_action,
            idempotency_key=idempotency_key,
        )
        if content:
            try:
                self.retention.retain_memory_sync(
                    bank_id=resolve_bank_id(bank_id=bank_id, customer_name=customer_name),
                    customer_name=customer_name,
                    customer_id=customer_id,
                    content=content,
                    category=MemoryCategory.TROUBLESHOOTING_SUGGESTION,
                    outcome_status=OutcomeStatus.AI_SUGGESTED,
                    evidence_source=EvidenceSource.AI_AGENT,
                    issue_id=issue_id,
                    conversation_id=conversation_id,
                    recommendation_id=recommendation_id,
                    issue_category=analysis.fingerprint.issue_category,
                    allow_duplicate=False,
                )
            except Exception as exc:
                logger.warning("Failed to retain Resolution DNA attempt in Hindsight", extra={"extra_fields": {"error": str(exc)}})

    async def arecord_turn_attempt(
        self,
        *,
        analysis: ResolutionDNAAnalysis,
        customer_id: str,
        customer_name: str,
        bank_id: str,
        issue_id: str,
        conversation_id: str,
        recommendation_id: str,
        recommended_action: str,
        idempotency_key: str | None = None,
    ) -> None:
        content = self._prepare_dna_attempt(
            analysis=analysis,
            customer_id=customer_id,
            customer_name=customer_name,
            issue_id=issue_id,
            conversation_id=conversation_id,
            recommendation_id=recommendation_id,
            recommended_action=recommended_action,
            idempotency_key=idempotency_key,
        )
        if content:
            try:
                await self.retention.aretain_memory(
                    bank_id=resolve_bank_id(bank_id=bank_id, customer_name=customer_name),
                    customer_name=customer_name,
                    customer_id=customer_id,
                    content=content,
                    category=MemoryCategory.TROUBLESHOOTING_SUGGESTION,
                    outcome_status=OutcomeStatus.AI_SUGGESTED,
                    evidence_source=EvidenceSource.AI_AGENT,
                    issue_id=issue_id,
                    conversation_id=conversation_id,
                    recommendation_id=recommendation_id,
                    issue_category=analysis.fingerprint.issue_category,
                    allow_duplicate=False,
                )
            except Exception as exc:
                logger.warning("Failed to retain Resolution DNA attempt in Hindsight", extra={"extra_fields": {"error": str(exc)}})

    def _assemble_dashboard(
        self,
        *,
        customer_id: str,
        customer_name: str,
        bank_id: str,
        memory_context: RetrievedMemoryContext,
    ) -> ResolutionDNADashboardResponse:

        issues = self.issue_repo.list_issues_for_customer(customer_id)
        fp_rows = self.dna_repo.list_fingerprints_for_customer(customer_id)
        fp_by_issue = {r["issue_id"]: _row_to_fingerprint(r) for r in fp_rows}
        all_fps = list(fp_by_issue.values())

        issue_history: List[IssueHistorySummary] = []
        for iss in issues:
            fp = fp_by_issue.get(iss["id"])
            issue_history.append(
                IssueHistorySummary(
                    issue_id=iss["id"],
                    conversation_id=iss["conversation_id"],
                    title=iss["title"],
                    category=iss["category"],
                    status=iss["status"],
                    first_reported_at=fp.first_seen_at if fp and fp.first_seen_at else iss["created_at"],
                    last_occurrence_at=fp.last_seen_at if fp and fp.last_seen_at else iss["updated_at"],
                    occurrence_count=fp.occurrence_count if fp else 1,
                    fingerprint=fp,
                )
            )

        attempts = self.history_tracker.get_customer_attempts(customer_id)
        link_rows = self.dna_repo.list_issue_links_for_customer(customer_id)
        issue_titles = {i["id"]: i["title"] for i in issues}
        relationships: List[IssueLinkView] = []
        for lrow in link_rows:
            try:
                cls_val = RecurrenceClassification(lrow["classification"])
            except ValueError:
                cls_val = RecurrenceClassification.RELATED_ISSUE
            relationships.append(
                IssueLinkView(
                    id=lrow["id"],
                    source_issue_id=lrow["source_issue_id"],
                    target_issue_id=lrow["target_issue_id"],
                    source_title=issue_titles.get(lrow["source_issue_id"]),
                    target_title=issue_titles.get(lrow["target_issue_id"]),
                    classification=cls_val,
                    confidence=float(lrow.get("confidence") or 0.0),
                    evidence=json.loads(lrow.get("evidence_json") or "[]"),
                    created_at=lrow["created_at"],
                )
            )

        # Build patterns & next-best action against latest issue if present
        latest_fp = (
            fp_by_issue.get(issues[0]["id"])
            if issues and issues[0]["id"] in fp_by_issue
            else (
                self.fingerprinter.extract_fingerprint(issues[0]["title"], issue_id=issues[0]["id"])
                if issues
                else None
            )
        )
        next_action: Optional[NextBestActionRecommendation] = None
        if latest_fp:
            latest_rec = self.recurrence_detector.detect_recurrence(
                customer_id=customer_id,
                current_fingerprint=latest_fp,
                current_issue_id=latest_fp.issue_id,
            )
            patterns = self.pattern_analyzer.analyze(
                current_fingerprint=latest_fp,
                recurrence=latest_rec,
                attempts=attempts,
                all_fingerprints=all_fps,
                memory_context=memory_context,
            )
            next_action = self.recommender.recommend(
                fingerprint=latest_fp,
                recurrence=latest_rec,
                patterns=patterns,
            )
        else:
            patterns = self.pattern_analyzer.analyze(
                current_fingerprint=self.fingerprinter.extract_fingerprint("general support status"),
                recurrence=self.recurrence_detector.detect_recurrence(
                    customer_id=customer_id,
                    current_fingerprint=self.fingerprinter.extract_fingerprint("general support status"),
                ),
                attempts=attempts,
                all_fingerprints=all_fps,
                memory_context=memory_context,
            )

        total_attempts = len(attempts)
        confirmed_success_cnt = sum(1 for a in attempts if a.outcome_state == AttemptOutcomeState.CONFIRMED_SUCCESSFUL)
        failed_cnt = sum(1 for a in attempts if a.outcome_state == AttemptOutcomeState.FAILED)
        temp_cnt = sum(1 for a in attempts if a.outcome_state == AttemptOutcomeState.TEMPORARILY_SUCCESSFUL or a.issue_returned)
        metrics = {
            "total_issues": len(issue_history),
            "total_attempts": total_attempts,
            "confirmed_success_count": confirmed_success_cnt,
            "failed_count": failed_cnt,
            "temporary_success_count": temp_cnt,
            "recurrence_links_count": len(relationships),
        }

        return ResolutionDNADashboardResponse(
            customer_id=customer_id,
            customer_name=customer_name,
            bank_id=bank_id,
            memory_available=memory_context.available,
            issue_history=issue_history,
            troubleshooting_timeline=attempts,
            patterns=patterns,
            next_best_action=next_action,
            issue_relationships=relationships,
            metrics=metrics,
        )

    def get_dashboard(
        self,
        *,
        customer_id: str,
        include_reflection: bool = False,
    ) -> ResolutionDNADashboardResponse:
        profile = self.customer_repo.get_by_id(customer_id)
        if not profile:
            raise ValueError(f"Customer profile not found: {customer_id}")

        bank_id = profile["bank_id"]
        customer_name = profile["full_name"]
        memory_context = self.retrieval.retrieve_context_sync(
            bank_id=bank_id,
            customer_name=customer_name,
            customer_id=customer_id,
            query="troubleshooting history failed resolved recurring issues",
        )
        if include_reflection and memory_context.available:
            self.reflection.reflect_customer_history_sync(
                bank_id=bank_id,
                customer_name=customer_name,
                customer_id=customer_id,
                focus_query="Summarize confirmed successes, confirmed failures, relapsed temporary fixes, and recurring issue patterns.",
            )
        return self._assemble_dashboard(
            customer_id=customer_id,
            customer_name=customer_name,
            bank_id=bank_id,
            memory_context=memory_context,
        )

    async def aget_dashboard(
        self,
        *,
        customer_id: str,
        include_reflection: bool = False,
    ) -> ResolutionDNADashboardResponse:
        profile = self.customer_repo.get_by_id(customer_id)
        if not profile:
            raise ValueError(f"Customer profile not found: {customer_id}")

        bank_id = profile["bank_id"]
        customer_name = profile["full_name"]
        memory_context = await self.retrieval.aretrieve_context(
            bank_id=bank_id,
            customer_name=customer_name,
            customer_id=customer_id,
            query="troubleshooting history failed resolved recurring issues",
        )
        if include_reflection and memory_context.available:
            await self.reflection.areflect_customer_history(
                bank_id=bank_id,
                customer_name=customer_name,
                customer_id=customer_id,
                focus_query="Summarize confirmed successes, confirmed failures, relapsed temporary fixes, and recurring issue patterns.",
            )
        return self._assemble_dashboard(
            customer_id=customer_id,
            customer_name=customer_name,
            bank_id=bank_id,
            memory_context=memory_context,
        )
