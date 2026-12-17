"""Handoff DNA & Human Support Escalation Service."""

from __future__ import annotations

import json
from typing import Any

from app.core.exceptions import AuthorizationError, NotFoundError
from app.core.security import AuthenticatedActor
from app.database.connection import DatabaseManager, utcnow_iso
from app.database.repositories import (
    AuditRepository,
    ConversationRepository,
    CustomerRepository,
    IssueAndFeedbackRepository,
    new_id,
)
from app.intelligence.effort_shield import EffortAndFrustrationEngine
from app.intelligence.promise_ledger import PromiseLedgerService
from app.realtime.event_bus import RealtimeEventBus, get_event_bus
from app.resolution_dna.manager import ResolutionDNAManager


class HandoffDNAService:
    """Builds structured human handoff packages so customers never repeat their story."""

    def __init__(self, db: DatabaseManager, event_bus: RealtimeEventBus | None = None):
        self.db = db
        self.customers = CustomerRepository(db)
        self.conversations = ConversationRepository(db)
        self.issues = IssueAndFeedbackRepository(db)
        self.audit = AuditRepository(db)
        self.effort = EffortAndFrustrationEngine(db)
        self.promises = PromiseLedgerService(db, event_bus=event_bus)
        self.dna = ResolutionDNAManager(db)
        self.bus = event_bus or get_event_bus()

    def build_handoff_package(
        self,
        *,
        customer_id: str,
        conversation_id: str,
        reason: str,
    ) -> dict[str, Any]:
        profile = self.customers.get_by_id(customer_id) or {}
        conv = self.conversations.get_by_id(conversation_id) or {}
        issue = self.issues.get_open_issue_for_conversation(conversation_id) or {}
        messages = self.conversations.list_messages(conversation_id)[-8:]
        recs = self.issues.list_recommendations_for_conversation(conversation_id)
        effort_metrics = self.effort.evaluate_customer(customer_id)
        dna_dash = self.dna.get_dashboard(customer_id=customer_id, include_reflection=False)
        pending_promises = self.db.fetch_all(
            "SELECT id, promise_text, responsible_team, status, due_at FROM promises WHERE customer_id = ? AND status IN ('PENDING', 'IN_PROGRESS', 'OVERDUE')",
            (customer_id,),
        )

        prefs = json.loads(profile.get("preferences_json") or "{}")
        env = prefs.get("environment") if isinstance(prefs.get("environment"), dict) else {}
        customer_asks = [m["content"][:220] for m in messages if m.get("sender_type") == "customer"]

        return {
            "customer_context": {
                "customer_id": customer_id,
                "name": profile.get("full_name"),
                "tier": profile.get("tier", "standard"),
                "environment": env,
            },
            "main_issue": {
                "issue_id": issue.get("id"),
                "title": issue.get("title") or conv.get("title") or "Support escalation",
                "category": issue.get("category") or conv.get("issue_category") or "general_inquiry",
                "status": issue.get("status", "unresolved"),
            },
            "conversation_summary": " -> ".join(customer_asks[-3:]) or conv.get("title") or reason,
            "previous_attempts": [
                {
                    "action": r.get("recommended_action"),
                    "status": r.get("status"),
                    "updated_at": r.get("updated_at"),
                }
                for r in recs
            ],
            "confirmed_outcomes": {
                "failed": dna_dash.patterns.repeated_failed_solutions,
                "temporary": dna_dash.patterns.temporary_solutions,
                "successful": dna_dash.patterns.confirmed_successful_solutions,
            },
            "unresolved_questions": dna_dash.patterns.unknown_diagnostics,
            "important_evidence": [p.summary for p in dna_dash.patterns.confirmed_facts[:4]],
            "pending_promises": pending_promises,
            "customer_effort_spent": effort_metrics,
            "recommended_next_step": dna_dash.next_best_action.model_dump() if dna_dash.next_best_action else None,
        }

    def create_escalation(
        self,
        actor: AuthenticatedActor,
        *,
        conversation_id: str,
        reason: str,
        priority: str | None = None,
    ) -> dict[str, Any]:
        conv = self.conversations.get_by_id(conversation_id)
        if not conv:
            raise NotFoundError("Conversation not found")
        if actor.role != "admin" and conv["customer_id"] != actor.customer_id:
            raise AuthorizationError("Cannot escalate another customer's conversation")

        customer_id = conv["customer_id"]
        existing = self.db.fetch_one(
            "SELECT * FROM escalations WHERE conversation_id = ? AND status != 'RESOLVED' ORDER BY created_at DESC LIMIT 1",
            (conversation_id,),
        )
        if existing:
            return self._serialize(existing)

        issue = self.issues.get_open_issue_for_conversation(conversation_id)
        effort_metrics = self.effort.evaluate_customer(customer_id)
        debt_score = float(effort_metrics.get("frustration_debt_score") or 0.0)
        resolved_priority = priority or ("urgent" if debt_score >= 60 else "high" if debt_score >= 30 else "normal")
        package = self.build_handoff_package(
            customer_id=customer_id,
            conversation_id=conversation_id,
            reason=reason,
        )

        esc_id = new_id("esc")
        now = utcnow_iso()
        self.db.execute(
            """
            INSERT INTO escalations (
                id, customer_id, conversation_id, issue_id, status, priority,
                frustration_debt_score, handoff_package_json, reason, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, 'OPEN', ?, ?, ?, ?, ?, ?)
            """,
            (
                esc_id,
                customer_id,
                conversation_id,
                issue.get("id") if issue else None,
                resolved_priority,
                debt_score,
                json.dumps(package),
                reason.strip() or "Customer requested human support assistance",
                now,
                now,
            ),
        )
        self.conversations.update_status(conversation_id, "escalated")
        if issue:
            self.issues.update_issue_status(issue["id"], "unresolved")
        self.audit.log_event(
            event_type="escalation.created",
            resource_type="escalation",
            resource_id=esc_id,
            actor_user_id=actor.user_id,
            customer_id=customer_id,
            detail={"conversation_id": conversation_id, "priority": resolved_priority},
        )
        self.bus.publish(
            event_type="escalation.created",
            customer_id=customer_id,
            conversation_id=conversation_id,
            data={"escalation_id": esc_id, "priority": resolved_priority, "reason": reason},
            db=self.db,
        )
        row = self.db.fetch_one("SELECT * FROM escalations WHERE id = ?", (esc_id,))
        return self._serialize(row)  # type: ignore[arg-type]

    def list_escalations(self, actor: AuthenticatedActor, customer_id: str | None = None) -> list[dict[str, Any]]:
        if actor.role != "admin":
            scope_id = actor.customer_id
            if not scope_id:
                return []
        else:
            scope_id = customer_id

        if scope_id:
            rows = self.db.fetch_all(
                """
                SELECT e.*, cp.full_name AS customer_name, cp.email AS customer_email
                FROM escalations e JOIN customer_profiles cp ON cp.id = e.customer_id
                WHERE e.customer_id = ?
                ORDER BY e.created_at DESC
                """,
                (scope_id,),
            )
        else:
            rows = self.db.fetch_all(
                """
                SELECT e.*, cp.full_name AS customer_name, cp.email AS customer_email
                FROM escalations e JOIN customer_profiles cp ON cp.id = e.customer_id
                ORDER BY CASE e.status WHEN 'OPEN' THEN 0 WHEN 'AGENT_CONNECTED' THEN 1 WHEN 'IN_PROGRESS' THEN 2 ELSE 3 END, e.created_at DESC
                """
            )
        return [self._serialize(r) for r in rows]

    def update_escalation(
        self,
        actor: AuthenticatedActor,
        *,
        escalation_id: str,
        status: str,
        agent_name: str | None = None,
    ) -> dict[str, Any]:
        if actor.role != "admin":
            raise AuthorizationError("Only support staff can join or update escalations")
        row = self.db.fetch_one("SELECT * FROM escalations WHERE id = ?", (escalation_id,))
        if not row:
            raise NotFoundError("Escalation not found")
        now = utcnow_iso()
        assigned = agent_name or actor.full_name
        self.db.execute(
            """
            UPDATE escalations
            SET status = ?, assigned_agent_name = COALESCE(?, assigned_agent_name), updated_at = ?
            WHERE id = ?
            """,
            (status, assigned, now, escalation_id),
        )
        if status == "AGENT_CONNECTED":
            self.bus.publish(
                event_type="agent.connected",
                customer_id=row["customer_id"],
                conversation_id=row["conversation_id"],
                data={"escalation_id": escalation_id, "agent_name": assigned},
                db=self.db,
            )
        else:
            self.bus.publish(
                event_type="resolution.updated",
                customer_id=row["customer_id"],
                conversation_id=row["conversation_id"],
                data={"escalation_id": escalation_id, "status": status},
                db=self.db,
            )
        updated = self.db.fetch_one(
            """
            SELECT e.*, cp.full_name AS customer_name, cp.email AS customer_email
            FROM escalations e JOIN customer_profiles cp ON cp.id = e.customer_id
            WHERE e.id = ?
            """,
            (escalation_id,),
        )
        return self._serialize(updated)  # type: ignore[arg-type]

    @staticmethod
    def _serialize(row: dict[str, Any]) -> dict[str, Any]:
        out = dict(row)
        try:
            out["handoff_package"] = json.loads(row.get("handoff_package_json") or "{}")
        except Exception:
            out["handoff_package"] = {}
        out.pop("handoff_package_json", None)
        return out
