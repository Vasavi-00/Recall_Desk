"""Conversation and chat orchestration service."""

from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator

from app.agents.agent import AgentResponse, SupportAgent
from app.agents.issue_classifier import IssueClassifier
from app.core.exceptions import AuthorizationError, NotFoundError, ValidationError
from app.core.security import AuthenticatedActor
from app.database.connection import DatabaseManager, utcnow_iso
from app.database.repositories import (
    AuditRepository,
    ConversationRepository,
    CustomerRepository,
    IssueAndFeedbackRepository,
    KnowledgeRepository,
    new_id,
)
from app.intelligence.effort_shield import EffortAndFrustrationEngine
from app.intelligence.truth_engine import MemoryTruthEngine
from app.realtime.event_bus import RealtimeEventBus, get_event_bus
from app.resolution_dna.manager import ResolutionDNAManager
from app.resolution_dna.models import RecurrenceClassification
from app.schemas.chat import (
    ChatMessageRequest,
    ChatMessageResponse,
    ConversationDetailResponse,
    ConversationListResponse,
    ConversationSummaryView,
    MessageView,
    RecommendationView,
)


class ConversationService:
    def __init__(self, db: DatabaseManager, agent: SupportAgent | None = None):
        self.db = db
        self.agent = agent or SupportAgent()
        self.conversations = ConversationRepository(db)
        self.customers = CustomerRepository(db)
        self.issues = IssueAndFeedbackRepository(db)
        self.knowledge = KnowledgeRepository(db)
        self.audit = AuditRepository(db)
        self.dna_manager = ResolutionDNAManager(db, memory_client=self.agent._memory_client)
        self.effort_engine = EffortAndFrustrationEngine(db)
        self.truth_engine = MemoryTruthEngine(db)
        self.event_bus: RealtimeEventBus = get_event_bus()

    def _resolve_target_customer(
        self,
        actor: AuthenticatedActor,
        payload: ChatMessageRequest,
    ) -> tuple[str, str, str]:
        if actor.role == "admin":
            target_id = payload.customer_id
            if not target_id and payload.conversation_id:
                conv = self.conversations.get_by_id(payload.conversation_id)
                if conv is None:
                    raise NotFoundError("Conversation not found")
                target_id = conv["customer_id"]
            if not target_id:
                raise ValidationError("Select a customer or conversation before sending a message")
            profile = self.customers.get_by_id(target_id)
            if profile is None:
                raise NotFoundError("Customer not found")
            return profile["id"], profile["bank_id"], profile["full_name"]

        if not actor.customer_id or not actor.bank_id:
            raise AuthorizationError("Customer profile required to start support conversations")
        if payload.customer_id and payload.customer_id != actor.customer_id:
            raise AuthorizationError("You do not have access to another customer's support session")
        return actor.customer_id, actor.bank_id, actor.full_name

    def _build_previous_chats_context(
        self,
        customer_id: str,
        current_conversation_id: str | None,
        current_message: str,
        has_prior_turns_in_current: bool = False,
    ) -> tuple[str | None, bool, str]:
        """Synthesize past tickets & classify 5-state issue continuity."""
        convs, _ = self.conversations.list_for_customer(customer_id=customer_id, limit=6, offset=0)
        current_category = IssueClassifier().classify(current_message).category.value
        returning_detected = False
        continuity = "continuation" if has_prior_turns_in_current else "new_issue"
        prior_blocks: list[str] = []
        for conv in convs:
            if current_conversation_id and conv["id"] == current_conversation_id:
                continue
            conv_cat = conv.get("issue_category") or "general_inquiry"
            conv_status = conv.get("status") or "open"
            if conv_cat == current_category and current_category != "general_inquiry":
                returning_detected = True
                if conv_status == "resolved":
                    continuity = "relapsed_resolved_issue"
                elif continuity in {"new_issue", "related_issue"}:
                    continuity = "recurring_issue"
            elif continuity == "new_issue":
                continuity = "related_issue"
            msgs = self.conversations.list_messages(conv["id"])
            recs = self.issues.list_recommendations_for_conversation(conv["id"])
            customer_asks = [
                " ".join(str(m.get("content") or "").split())[:200]
                for m in msgs
                if m.get("sender_type") == "customer"
            ][-2:]
            rec_outcomes = [
                f"{str(r.get('recommended_action') or '')[:140]} [{r.get('status')}]"
                for r in recs[-2:]
            ]
            if not customer_asks and not rec_outcomes:
                continue
            block_lines = [
                f"- Past Ticket '{conv.get('title')}' (category: {conv_cat}, status: {conv_status}, date: {str(conv.get('updated_at') or '')[:10]})"
            ]
            if customer_asks:
                block_lines.append("  Customer reported: " + " | ".join(customer_asks))
            if rec_outcomes:
                block_lines.append("  Prior solutions & outcomes: " + " ; ".join(rec_outcomes))
            prior_blocks.append("\n".join(block_lines))
            if len(prior_blocks) >= 4:
                break
        return ("\n".join(prior_blocks) if prior_blocks else None), returning_detected, continuity

    def _load_stored_environment(self, customer_id: str) -> dict[str, str]:
        profile = self.customers.get_by_id(customer_id)
        if not profile:
            return {}
        try:
            prefs = json.loads(profile.get("preferences_json") or "{}")
            raw_env = prefs.get("environment")
            if isinstance(raw_env, dict):
                return {str(k): str(v) for k, v in raw_env.items() if v}
        except Exception:
            pass
        return {}

    def _persist_customer_state(
        self,
        customer_id: str,
        agent_resp: AgentResponse,
    ) -> None:
        """Persist updated customer environment and frustration state on the profile."""
        profile = self.customers.get_by_id(customer_id)
        if not profile:
            return
        try:
            prefs = json.loads(profile.get("preferences_json") or "{}")
        except Exception:
            prefs = {}
        if not isinstance(prefs, dict):
            prefs = {}
        existing_env = prefs.get("environment") if isinstance(prefs.get("environment"), dict) else {}
        merged_env = {**existing_env, **(agent_resp.customer_environment or {})}
        if merged_env:
            prefs["environment"] = merged_env
        prefs["frustration_level"] = agent_resp.frustration_level
        prefs["frustration_signals"] = agent_resp.frustration_signals
        prefs["frustration_updated_at"] = utcnow_iso()
        self.customers.update_preferences(customer_id=customer_id, preferences=prefs)

    def _prepare_turn_base(
        self,
        actor: AuthenticatedActor,
        payload: ChatMessageRequest,
    ) -> dict[str, Any]:
        customer_id, bank_id, customer_name = self._resolve_target_customer(actor, payload)
        message_text = payload.message.strip()
        if not message_text:
            raise ValidationError("Message cannot be empty")

        conversation_id = payload.conversation_id
        created_new_conversation = False
        history_text: str | None = None

        if conversation_id:
            conv = self.conversations.get_by_id(conversation_id)
            if conv is None:
                raise NotFoundError("Conversation not found")
            if actor.role != "admin" and conv["customer_id"] != customer_id:
                raise AuthorizationError("You do not have access to this conversation")
            prior_msgs = self.conversations.list_messages(conversation_id)[-8:]
            if prior_msgs:
                history_text = "\n".join(
                    f"{m['sender_type'].upper()}: {m['content'][:1600]}" for m in prior_msgs
                )
            issue = self.issues.get_open_issue_for_conversation(conversation_id)
            if issue is None:
                issue = self.issues.create_issue(
                    issue_id=new_id("iss"),
                    customer_id=customer_id,
                    conversation_id=conversation_id,
                    title=message_text[:120],
                    category=conv["issue_category"],
                )
            issue_id = issue["id"]
        else:
            conversation_id = new_id("conv")
            issue_id = new_id("iss")
            created_new_conversation = True
            self.conversations.create_conversation(
                conversation_id=conversation_id,
                customer_id=customer_id,
                title=message_text[:120],
                issue_category="general_inquiry",
            )
            self.issues.create_issue(
                issue_id=issue_id,
                customer_id=customer_id,
                conversation_id=conversation_id,
                title=message_text[:120],
                category="general_inquiry",
            )

        previous_chats_context, returning_detected, issue_continuity = self._build_previous_chats_context(
            customer_id,
            conversation_id,
            message_text,
            has_prior_turns_in_current=bool(history_text),
        )
        stored_environment = self._load_stored_environment(customer_id)
        classification = IssueClassifier().classify(message_text)

        # Persist any explicit facts stated by the customer (budget, brand preference) into Truth Engine
        for fk, fv in (classification.explicit_customer_facts or {}).items():
            if fv:
                self.truth_engine.record_fact(
                    customer_id=customer_id,
                    subject_key=f"preference.{fk}",
                    fact_text=f"{fk}: {fv}",
                    truth_status="customer_reported",
                    source="customer_statement",
                    confidence=0.92,
                    evidence_ref=conversation_id,
                )
        truth_records = self.truth_engine.list_facts(customer_id)
        user_message_id = new_id("msg")

        # Build authorized DB/health snapshot only when intent warrants it
        snapshot_parts: list[str] = []
        if classification.intent == "ticket_status":
            recent_issues = self.issues.list_issues_for_customer(customer_id)[:5]
            recent_promises = self.db.fetch_all(
                "SELECT promise_text, status, due_at FROM promises WHERE customer_id = ? ORDER BY created_at DESC LIMIT 5",
                (customer_id,),
            )
            if recent_issues:
                snapshot_parts.append(
                    "ACTUAL CUSTOMER TICKETS/ISSUES:\n"
                    + "\n".join(f"- [{i['status']}] {i['title']} (category={i['category']}, id={i['id']})" for i in recent_issues)
                )
            else:
                snapshot_parts.append("ACTUAL CUSTOMER TICKETS/ISSUES: None recorded in database.")
            if recent_promises:
                snapshot_parts.append(
                    "ACTUAL CUSTOMER PROMISES:\n"
                    + "\n".join(f"- [{p['status']}] {p['promise_text']} (due={p.get('due_at') or 'unscheduled'})" for p in recent_promises)
                )
        elif classification.intent == "service_status":
            db_ok = self.db.health_check().get("available", False)
            snapshot_parts.append(f"SYSTEM STATUS SNAPSHOT: database_available={db_ok}")
        system_or_ticket_snapshot = "\n".join(snapshot_parts) if snapshot_parts else None

        is_tech = classification.category.value in {"authentication", "technical_error", "payment"}
        route_plan = self.agent._router.route(intent=classification.intent, is_technical=is_tech)
        knowledge_articles: list[dict[str, Any]] | None = None
        if route_plan.use_knowledge_base:
            knowledge_articles = self.knowledge.retrieve_relevant(
                message_text,
                issue_category=classification.category.value,
                prior_context_text=previous_chats_context or history_text,
                limit=3,
            )

        if classification.intent in {"greeting", "product_purchase", "memory_recall", "service_status"}:
            effort_metrics = {}
            effort_context = None
        else:
            effort_metrics = self.effort_engine.evaluate_customer(customer_id)
            effort_context = self.effort_engine.to_prompt_context(effort_metrics)

        return {
            "customer_id": customer_id,
            "bank_id": bank_id,
            "customer_name": customer_name,
            "conversation_id": conversation_id,
            "created_new_conversation": created_new_conversation,
            "user_message_id": user_message_id,
            "issue_id": issue_id,
            "message_text": message_text,
            "classification": classification,
            "history_text": history_text,
            "previous_chats_context": previous_chats_context,
            "stored_environment": stored_environment,
            "truth_records": truth_records,
            "system_or_ticket_snapshot": system_or_ticket_snapshot,
            "knowledge_articles": knowledge_articles,
            "returning_issue_detected": returning_detected,
            "issue_continuity": issue_continuity,
            "dna_analysis": None,
            "effort_context": effort_context,
            "effort_metrics": effort_metrics,
        }

    def _finalize_dna_turn(self, ctx: dict[str, Any], dna_analysis: Any) -> dict[str, Any]:
        ctx["dna_analysis"] = dna_analysis
        if dna_analysis is None:
            return ctx
        customer_id = ctx["customer_id"]
        conversation_id = ctx["conversation_id"]
        issue_id = ctx["issue_id"]
        history_text = ctx["history_text"]
        self.event_bus.publish(
            event_type="memory.retrieved",
            customer_id=customer_id,
            conversation_id=conversation_id,
            data={"memory_available": dna_analysis.memory_available, "prior_attempts": len(dna_analysis.prior_attempts)},
        )
        self.event_bus.publish(
            event_type="issue.detected",
            customer_id=customer_id,
            conversation_id=conversation_id,
            data={
                "issue_id": issue_id,
                "category": dna_analysis.fingerprint.issue_category,
                "classification": dna_analysis.recurrence.classification.value,
            },
        )
        if dna_analysis.recurrence.classification == RecurrenceClassification.RESOLVED_ISSUE_RETURNED:
            ctx["returning_issue_detected"] = True
            ctx["issue_continuity"] = "relapsed_resolved_issue"
        elif dna_analysis.recurrence.classification == RecurrenceClassification.RECURRING_ISSUE:
            ctx["returning_issue_detected"] = True
            ctx["issue_continuity"] = "recurring_issue"
        elif dna_analysis.recurrence.classification == RecurrenceClassification.UNRESOLVED_EXISTING_ISSUE and not history_text:
            ctx["returning_issue_detected"] = True
            ctx["issue_continuity"] = "recurring_issue"
        return ctx

    def _prepare_turn(
        self,
        actor: AuthenticatedActor,
        payload: ChatMessageRequest,
    ) -> dict[str, Any]:
        ctx = self._prepare_turn_base(actor, payload)
        if ctx["classification"].intent not in {"greeting", "product_purchase", "memory_recall", "service_status"}:
            dna_analysis = self.dna_manager.analyze_issue_turn(
                customer_id=ctx["customer_id"],
                customer_name=ctx["customer_name"],
                bank_id=ctx["bank_id"],
                message=ctx["message_text"],
                issue_id=ctx["issue_id"],
                conversation_id=ctx["conversation_id"],
                stored_environment=ctx["stored_environment"],
                has_prior_turns_in_conversation=bool(ctx["history_text"]),
                persist=True,
            )
            self._finalize_dna_turn(ctx, dna_analysis)
        return ctx

    async def _aprepare_turn(
        self,
        actor: AuthenticatedActor,
        payload: ChatMessageRequest,
    ) -> dict[str, Any]:
        ctx = self._prepare_turn_base(actor, payload)
        if ctx["classification"].intent not in {"greeting", "product_purchase", "memory_recall", "service_status"}:
            dna_analysis = await self.dna_manager.aanalyze_issue_turn(
                customer_id=ctx["customer_id"],
                customer_name=ctx["customer_name"],
                bank_id=ctx["bank_id"],
                message=ctx["message_text"],
                issue_id=ctx["issue_id"],
                conversation_id=ctx["conversation_id"],
                stored_environment=ctx["stored_environment"],
                has_prior_turns_in_conversation=bool(ctx["history_text"]),
                persist=True,
            )
            self._finalize_dna_turn(ctx, dna_analysis)
        return ctx

    def _check_idempotency(self, customer_id: str, idempotency_key: str | None) -> ChatMessageResponse | None:
        if not idempotency_key or not idempotency_key.strip():
            return None
        row = self.db.fetch_one(
            "SELECT response_json FROM chat_idempotency_keys WHERE idempotency_key = ? AND customer_id = ?",
            (idempotency_key.strip(), customer_id),
        )
        if not row:
            return None
        try:
            return ChatMessageResponse(**json.loads(row["response_json"]))
        except Exception:
            return None

    def _cleanup_empty_turn(self, ctx: dict[str, Any]) -> None:
        if not ctx.get("created_new_conversation"):
            return
        conv_id = ctx.get("conversation_id")
        if not conv_id:
            return
        try:
            msg_cnt = int(
                (self.db.fetch_one("SELECT COUNT(*) AS c FROM messages WHERE conversation_id = ?", (conv_id,)) or {}).get("c", 0)
            )
            if msg_cnt == 0:
                self.db.execute("DELETE FROM issue_fingerprints WHERE conversation_id = ?", (conv_id,))
                self.db.execute("DELETE FROM issues WHERE conversation_id = ?", (conv_id,))
                self.db.execute("DELETE FROM conversations WHERE id = ?", (conv_id,))
        except Exception:
            pass

    def _persist_turn_core(
        self,
        *,
        actor: AuthenticatedActor,
        customer_id: str,
        conversation_id: str,
        issue_id: str,
        user_message: str,
        user_message_id: str | None = None,
        agent_resp: AgentResponse,
        idempotency_key: str | None = None,
    ) -> tuple[str, ChatMessageResponse]:
        self.conversations.add_message(
            message_id=user_message_id or new_id("msg"),
            conversation_id=conversation_id,
            customer_id=customer_id,
            sender_type="customer",
            content=user_message,
            issue_category=agent_resp.issue_category,
        )

        ai_msg_id = new_id("msg")
        rec_id = new_id("rec")
        prevented_repeat = bool(
            agent_resp.blocked_failed_solutions and not agent_resp.repeated_failure_warning
        )

        ai_meta: dict[str, Any] = {
            "recommendation_id": rec_id,
            "is_troubleshooting": agent_resp.is_troubleshooting,
            "recommended_action": agent_resp.recommended_action,
            "reason_for_recommendation": agent_resp.reason_for_recommendation,
            "relevant_history": agent_resp.relevant_history,
            "clarification_required": agent_resp.clarification_required,
            "confidence": agent_resp.confidence,
            "blocked_failed_solutions": agent_resp.blocked_failed_solutions,
            "prior_successful_solutions": agent_resp.prior_successful_solutions,
            "missing_diagnostics": agent_resp.missing_diagnostics,
            "detected_constraints": agent_resp.detected_constraints,
            "detected_preferences": agent_resp.detected_preferences,
            "escalation_recommended": agent_resp.escalation_recommended,
            "escalation_reason": agent_resp.escalation_reason,
            "memory_available": agent_resp.memory_available,
            "memory_stored": agent_resp.memory_stored,
            "used_reflection": agent_resp.used_reflection,
            "researched_sources": agent_resp.researched_sources,
            "knowledge_sources": agent_resp.knowledge_sources,
            "suggested_replies": agent_resp.suggested_replies,
            "issue_continuity": agent_resp.issue_continuity,
            "sentiment": agent_resp.sentiment,
            "frustration_level": agent_resp.frustration_level,
            "frustration_signals": agent_resp.frustration_signals,
            "customer_environment": agent_resp.customer_environment,
            "returning_issue_detected": agent_resp.returning_issue_detected,
            "detected_commitments": agent_resp.detected_commitments,
            "resolution_dna": agent_resp.resolution_dna_summary,
            "execution_diagnostics": agent_resp.execution_diagnostics,
            "token_usage": agent_resp.token_usage.model_dump(),
            "model": agent_resp.model,
        }
        self.conversations.add_message(
            message_id=ai_msg_id,
            conversation_id=conversation_id,
            customer_id=customer_id,
            sender_type="ai",
            content=agent_resp.customer_message,
            issue_category=agent_resp.issue_category,
            metadata=ai_meta,
        )

        self.issues.create_recommendation(
            recommendation_id=rec_id,
            conversation_id=conversation_id,
            issue_id=issue_id,
            customer_id=customer_id,
            message_id=ai_msg_id,
            recommended_action=agent_resp.recommended_action,
            reason=agent_resp.reason_for_recommendation,
            blocked_failed=agent_resp.blocked_failed_solutions,
            confidence=agent_resp.confidence,
            clarification_required=agent_resp.clarification_required,
            prevented_repeat_failure=prevented_repeat,
        )

        self.db.execute(
            "UPDATE issues SET category = ?, updated_at = ? WHERE id = ?",
            (agent_resp.issue_category, utcnow_iso(), issue_id),
        )
        self.conversations.update_status(
            conversation_id,
            status="needs_feedback" if agent_resp.is_troubleshooting else "open",
            issue_category=agent_resp.issue_category,
        )
        self._persist_customer_state(customer_id, agent_resp)
        for env_k, env_v in (agent_resp.customer_environment or {}).items():
            if env_v:
                self.truth_engine.record_fact(
                    customer_id=customer_id,
                    subject_key=f"environment.{env_k}",
                    fact_text=f"{env_k}: {env_v}",
                    truth_status="customer_reported",
                    source="customer_statement",
                    confidence=0.85,
                    evidence_ref=conversation_id,
                )
        self.event_bus.publish(
            event_type="message.completed",
            customer_id=customer_id,
            conversation_id=conversation_id,
            data={
                "message_id": ai_msg_id,
                "recommendation_id": rec_id,
                "issue_category": agent_resp.issue_category,
            },
            db=self.db,
        )
        self.audit.log_event(
            event_type="chat.message",
            resource_type="conversation",
            resource_id=conversation_id,
            actor_user_id=actor.user_id,
            customer_id=customer_id,
            detail={
                "issue_category": agent_resp.issue_category,
                "recommendation_id": rec_id,
                "used_reflection": agent_resp.used_reflection,
                "memory_available": agent_resp.memory_available,
            },
        )

        # Auto-distill reusable technical/informational knowledge acquired from live research
        intent_val = (agent_resp.execution_diagnostics or {}).get("intent_detected")
        if (
            agent_resp.researched_sources
            and not agent_resp.knowledge_sources
            and intent_val in {"explanation", "troubleshooting", "followup"}
            and agent_resp.confidence in {"high", "medium"}
        ):
            try:
                summary_src = "; ".join(
                    f"{r.get('title')} ({r.get('source')})"
                    for r in agent_resp.researched_sources[:2]
                    if r.get("title")
                )
                self.knowledge.learn_from_resolution(
                    title=user_message[:110],
                    category=agent_resp.issue_category,
                    summary=f"{agent_resp.recommended_action or user_message[:120]} [Auto-acquired from {summary_src or 'live research'}]",
                    steps=[
                        step
                        for step in [
                            agent_resp.recommended_action,
                            agent_resp.reason_for_recommendation,
                        ]
                        if step
                    ],
                    symptom_keywords=[
                        agent_resp.issue_category,
                        *[
                            str(r.get("title") or "").split()[0].lower()
                            for r in agent_resp.researched_sources[:3]
                            if str(r.get("title") or "").strip()
                        ],
                    ],
                    product_version="Auto-Acquired",
                    increment_verified=False,
                )
            except Exception:
                pass

        resp_obj = ChatMessageResponse(
            conversation_id=conversation_id,
            issue_id=issue_id,
            message_id=ai_msg_id,
            recommendation_id=rec_id,
            customer_message=agent_resp.customer_message,
            issue_category=agent_resp.issue_category,
            is_troubleshooting=agent_resp.is_troubleshooting,
            relevant_history=agent_resp.relevant_history,
            recommended_action=agent_resp.recommended_action,
            reason_for_recommendation=agent_resp.reason_for_recommendation,
            clarification_required=agent_resp.clarification_required,
            confidence=agent_resp.confidence,
            blocked_failed_solutions=agent_resp.blocked_failed_solutions,
            prior_successful_solutions=agent_resp.prior_successful_solutions,
            missing_diagnostics=agent_resp.missing_diagnostics,
            detected_constraints=agent_resp.detected_constraints,
            detected_preferences=agent_resp.detected_preferences,
            escalation_recommended=agent_resp.escalation_recommended,
            escalation_reason=agent_resp.escalation_reason,
            memory_available=agent_resp.memory_available,
            memory_stored=agent_resp.memory_stored,
            used_reflection=agent_resp.used_reflection,
            reflection_summary=(
                agent_resp.reflection_summary.model_dump()
                if agent_resp.reflection_summary is not None
                else None
            ),
            repeated_failure_warning=agent_resp.repeated_failure_warning,
            researched_sources=agent_resp.researched_sources,
            knowledge_sources=agent_resp.knowledge_sources,
            suggested_replies=agent_resp.suggested_replies,
            issue_continuity=agent_resp.issue_continuity,
            sentiment=agent_resp.sentiment,
            frustration_level=agent_resp.frustration_level,
            frustration_signals=agent_resp.frustration_signals,
            customer_environment=agent_resp.customer_environment,
            returning_issue_detected=agent_resp.returning_issue_detected,
            detected_commitments=agent_resp.detected_commitments,
            resolution_dna=agent_resp.resolution_dna_summary,
            execution_diagnostics=agent_resp.execution_diagnostics if actor.role == "admin" else None,
            token_usage=agent_resp.token_usage.model_dump(),
            model=agent_resp.model,
        )
        if idempotency_key and idempotency_key.strip():
            try:
                self.db.execute(
                    """
                    INSERT INTO chat_idempotency_keys (idempotency_key, customer_id, response_json, created_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT (idempotency_key) DO NOTHING
                    """,
                    (idempotency_key.strip(), customer_id, resp_obj.model_dump_json(), utcnow_iso()),
                )
            except Exception:
                pass
        return rec_id, resp_obj

    def _persist_turn(
        self,
        *,
        actor: AuthenticatedActor,
        customer_id: str,
        conversation_id: str,
        issue_id: str,
        user_message: str,
        user_message_id: str | None = None,
        agent_resp: AgentResponse,
        dna_analysis: Any = None,
        bank_id: str | None = None,
        customer_name: str | None = None,
        idempotency_key: str | None = None,
    ) -> ChatMessageResponse:
        rec_id, resp_obj = self._persist_turn_core(
            actor=actor,
            customer_id=customer_id,
            conversation_id=conversation_id,
            issue_id=issue_id,
            user_message=user_message,
            user_message_id=user_message_id,
            agent_resp=agent_resp,
            idempotency_key=idempotency_key,
        )
        if dna_analysis is not None and agent_resp.is_troubleshooting:
            self.dna_manager.record_turn_attempt(
                analysis=dna_analysis,
                customer_id=customer_id,
                customer_name=customer_name or "Customer",
                bank_id=bank_id or customer_id,
                issue_id=issue_id,
                conversation_id=conversation_id,
                recommendation_id=rec_id,
                recommended_action=agent_resp.recommended_action,
            )
        return resp_obj

    async def _apersist_turn(
        self,
        *,
        actor: AuthenticatedActor,
        customer_id: str,
        conversation_id: str,
        issue_id: str,
        user_message: str,
        user_message_id: str | None = None,
        agent_resp: AgentResponse,
        dna_analysis: Any = None,
        bank_id: str | None = None,
        customer_name: str | None = None,
        idempotency_key: str | None = None,
    ) -> ChatMessageResponse:
        rec_id, resp_obj = self._persist_turn_core(
            actor=actor,
            customer_id=customer_id,
            conversation_id=conversation_id,
            issue_id=issue_id,
            user_message=user_message,
            user_message_id=user_message_id,
            agent_resp=agent_resp,
            idempotency_key=idempotency_key,
        )
        if dna_analysis is not None and agent_resp.is_troubleshooting:
            await self.dna_manager.arecord_turn_attempt(
                analysis=dna_analysis,
                customer_id=customer_id,
                customer_name=customer_name or "Customer",
                bank_id=bank_id or customer_id,
                issue_id=issue_id,
                conversation_id=conversation_id,
                recommendation_id=rec_id,
                recommended_action=agent_resp.recommended_action,
            )
        return resp_obj

    async def ahandle_message(
        self,
        actor: AuthenticatedActor,
        payload: ChatMessageRequest,
    ) -> ChatMessageResponse:
        target_customer_id, _, _ = self._resolve_target_customer(actor, payload)
        cached = self._check_idempotency(target_customer_id, payload.idempotency_key)
        if cached is not None:
            return cached
        ctx = await self._aprepare_turn(actor, payload)
        try:
            agent_resp = await self.agent.agenerate_response(
                customer_message=payload.message.strip(),
                bank_id=ctx["bank_id"],
                customer_name=ctx["customer_name"],
                customer_id=ctx["customer_id"],
                conversation_id=ctx["conversation_id"],
                user_message_id=ctx["user_message_id"],
                issue_id=ctx["issue_id"],
                conversation_history_text=ctx["history_text"],
                previous_chats_context=ctx["previous_chats_context"],
                stored_environment=ctx["stored_environment"],
                returning_issue_detected=ctx["returning_issue_detected"],
                issue_continuity=ctx["issue_continuity"],
                force_reflection=payload.force_reflection,
                resolution_dna_analysis=ctx["dna_analysis"],
                effort_context=ctx["effort_context"],
                truth_records=ctx["truth_records"],
                system_or_ticket_snapshot=ctx["system_or_ticket_snapshot"],
                knowledge_articles=ctx["knowledge_articles"],
            )
        except BaseException:
            self._cleanup_empty_turn(ctx)
            raise
        return await self._apersist_turn(
            actor=actor,
            customer_id=ctx["customer_id"],
            conversation_id=ctx["conversation_id"],
            issue_id=ctx["issue_id"],
            user_message=payload.message.strip(),
            user_message_id=ctx["user_message_id"],
            agent_resp=agent_resp,
            dna_analysis=ctx["dna_analysis"],
            bank_id=ctx["bank_id"],
            customer_name=ctx["customer_name"],
            idempotency_key=payload.idempotency_key,
        )

    async def ahandle_message_stream(
        self,
        actor: AuthenticatedActor,
        payload: ChatMessageRequest,
    ) -> AsyncIterator[dict[str, Any]]:
        target_customer_id, _, _ = self._resolve_target_customer(actor, payload)
        cached = self._check_idempotency(target_customer_id, payload.idempotency_key)
        if cached is not None:
            yield {"type": "status", "stage": "deduplicated", "message": "Returning recorded response..."}
            yield {"type": "replace", "text": cached.customer_message}
            yield {"type": "done", "response": cached.model_dump()}
            return

        ctx = await self._aprepare_turn(actor, payload)
        user_msg = payload.message.strip()

        self.event_bus.publish(
            event_type="message.started",
            customer_id=ctx["customer_id"],
            conversation_id=ctx["conversation_id"],
            data={"issue_id": ctx["issue_id"]},
        )

        final_agent_resp: AgentResponse | None = None
        try:
            async for event in self.agent.agenerate_stream(
                customer_message=user_msg,
                bank_id=ctx["bank_id"],
                customer_name=ctx["customer_name"],
                customer_id=ctx["customer_id"],
                conversation_id=ctx["conversation_id"],
                user_message_id=ctx["user_message_id"],
                issue_id=ctx["issue_id"],
                conversation_history_text=ctx["history_text"],
                previous_chats_context=ctx["previous_chats_context"],
                stored_environment=ctx["stored_environment"],
                returning_issue_detected=ctx["returning_issue_detected"],
                issue_continuity=ctx["issue_continuity"],
                force_reflection=payload.force_reflection,
                resolution_dna_analysis=ctx["dna_analysis"],
                effort_context=ctx["effort_context"],
                truth_records=ctx["truth_records"],
                system_or_ticket_snapshot=ctx["system_or_ticket_snapshot"],
                knowledge_articles=ctx["knowledge_articles"],
            ):
                if event["type"] == "final":
                    final_agent_resp = event["agent_response"]
                else:
                    if event["type"] == "delta":
                        self.event_bus.publish(
                            event_type="message.delta",
                            customer_id=ctx["customer_id"],
                            conversation_id=ctx["conversation_id"],
                            data={"length": len(event.get("text") or "")},
                        )
                    yield event
        except asyncio.CancelledError:
            self._cleanup_empty_turn(ctx)
            self.event_bus.publish(
                event_type="message.failed",
                customer_id=ctx["customer_id"],
                conversation_id=ctx["conversation_id"],
                data={"error": "cancelled"},
            )
            raise
        except Exception as exc:
            self._cleanup_empty_turn(ctx)
            self.event_bus.publish(
                event_type="message.failed",
                customer_id=ctx["customer_id"],
                conversation_id=ctx["conversation_id"],
                data={"error": str(exc)},
                db=self.db,
            )
            raise

        if final_agent_resp is None:
            self._cleanup_empty_turn(ctx)
            raise ValidationError("AI agent ended without returning a response")

        persisted = await self._apersist_turn(
            actor=actor,
            customer_id=ctx["customer_id"],
            conversation_id=ctx["conversation_id"],
            issue_id=ctx["issue_id"],
            user_message=user_msg,
            user_message_id=ctx["user_message_id"],
            agent_resp=final_agent_resp,
            dna_analysis=ctx["dna_analysis"],
            bank_id=ctx["bank_id"],
            customer_name=ctx["customer_name"],
            idempotency_key=payload.idempotency_key,
        )
        yield {"type": "done", "response": persisted.model_dump()}

    def handle_message_sync(
        self,
        actor: AuthenticatedActor,
        payload: ChatMessageRequest,
    ) -> ChatMessageResponse:
        target_customer_id, _, _ = self._resolve_target_customer(actor, payload)
        cached = self._check_idempotency(target_customer_id, payload.idempotency_key)
        if cached is not None:
            return cached
        ctx = self._prepare_turn(actor, payload)
        try:
            agent_resp = self.agent.generate_response_sync(
                customer_message=payload.message.strip(),
                bank_id=ctx["bank_id"],
                customer_name=ctx["customer_name"],
                customer_id=ctx["customer_id"],
                conversation_id=ctx["conversation_id"],
                user_message_id=ctx["user_message_id"],
                issue_id=ctx["issue_id"],
                conversation_history_text=ctx["history_text"],
                previous_chats_context=ctx["previous_chats_context"],
                stored_environment=ctx["stored_environment"],
                returning_issue_detected=ctx["returning_issue_detected"],
                issue_continuity=ctx["issue_continuity"],
                force_reflection=payload.force_reflection,
                resolution_dna_analysis=ctx["dna_analysis"],
                effort_context=ctx["effort_context"],
                truth_records=ctx["truth_records"],
                system_or_ticket_snapshot=ctx["system_or_ticket_snapshot"],
                knowledge_articles=ctx["knowledge_articles"],
            )
        except BaseException:
            self._cleanup_empty_turn(ctx)
            raise
        return self._persist_turn(
            actor=actor,
            customer_id=ctx["customer_id"],
            conversation_id=ctx["conversation_id"],
            issue_id=ctx["issue_id"],
            user_message=payload.message.strip(),
            user_message_id=ctx["user_message_id"],
            agent_resp=agent_resp,
            dna_analysis=ctx["dna_analysis"],
            bank_id=ctx["bank_id"],
            customer_name=ctx["customer_name"],
            idempotency_key=payload.idempotency_key,
        )

    def list_conversations(
        self,
        actor: AuthenticatedActor,
        *,
        search: str | None = None,
        issue_category: str | None = None,
        status: str | None = None,
        customer_id: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> ConversationListResponse:
        if actor.role == "admin":
            scope_customer_id = customer_id
        else:
            scope_customer_id = actor.customer_id
            if not scope_customer_id:
                return ConversationListResponse(items=[], total=0, limit=limit, offset=offset)

        rows, total = self.conversations.list_for_customer(
            customer_id=scope_customer_id,
            search=search,
            issue_category=issue_category,
            status=status,
            start_date=start_date,
            end_date=end_date,
            limit=max(1, min(100, limit)),
            offset=max(0, offset),
        )
        items = [ConversationSummaryView(**row) for row in rows]
        return ConversationListResponse(items=items, total=total, limit=limit, offset=offset)

    def get_conversation_detail(
        self,
        actor: AuthenticatedActor,
        conversation_id: str,
    ) -> ConversationDetailResponse:
        conv = self.conversations.get_by_id(conversation_id)
        if conv is None:
            raise NotFoundError("Conversation not found")
        if actor.role != "admin" and conv["customer_id"] != actor.customer_id:
            raise AuthorizationError("You do not have permission to view this conversation")

        raw_messages = self.conversations.list_messages(conversation_id)
        messages = []
        for m in raw_messages:
            meta = json.loads(m["metadata_json"] or "{}")
            if actor.role != "admin" and isinstance(meta, dict):
                meta.pop("execution_diagnostics", None)
            messages.append(
                MessageView(
                    id=m["id"],
                    sender_type=m["sender_type"],
                    content=m["content"],
                    issue_category=m["issue_category"],
                    metadata=meta,
                    created_at=m["created_at"],
                )
            )

        raw_recs = self.issues.list_recommendations_for_conversation(conversation_id)
        recommendations = [
            RecommendationView(
                id=r["id"],
                conversation_id=r["conversation_id"],
                issue_id=r["issue_id"],
                recommended_action=r["recommended_action"],
                reason=r["reason"],
                blocked_failed_solutions=json.loads(r["blocked_failed_json"] or "[]"),
                confidence=r["confidence"],
                clarification_required=bool(r["clarification_required"]),
                status=r["status"],
                created_at=r["created_at"],
                updated_at=r["updated_at"],
            )
            for r in raw_recs
        ]
        issue = self.issues.get_open_issue_for_conversation(conversation_id)
        return ConversationDetailResponse(
            conversation=ConversationSummaryView(**conv),
            messages=messages,
            recommendations=recommendations,
            issue=issue,
        )
