"""What-If Resolution Simulator & Interactive Resolution Replay service."""

from __future__ import annotations

import json
from typing import Any

from app.core.exceptions import AuthorizationError, NotFoundError
from app.core.security import AuthenticatedActor
from app.database.connection import DatabaseManager
from app.database.repositories import CustomerRepository, IssueAndFeedbackRepository
from app.intelligence.collective_radar import CollectiveAndRadarService
from app.resolution_dna.fingerprinter import IssueFingerprinter
from app.resolution_dna.knowledge import ResolutionKnowledgeEngine
from app.resolution_dna.manager import ResolutionDNAManager
from app.resolution_dna.recommender import _overlaps


class SimulatorAndReplayService:
    """Provides decision-support action simulation and full chronological resolution replay."""

    def __init__(self, db: DatabaseManager):
        self.db = db
        self.customers = CustomerRepository(db)
        self.issues = IssueAndFeedbackRepository(db)
        self.dna = ResolutionDNAManager(db)
        self.knowledge = ResolutionKnowledgeEngine()
        self.fingerprinter = IssueFingerprinter()
        self.collective = CollectiveAndRadarService(db)

    def simulate_actions(
        self,
        actor: AuthenticatedActor,
        *,
        customer_id: str,
        issue_text: str | None = None,
    ) -> dict[str, Any]:
        if actor.role != "admin" and actor.customer_id != customer_id:
            raise AuthorizationError("Cannot simulate actions for another customer")
        if not self.customers.get_by_id(customer_id):
            raise NotFoundError("Customer not found")

        dash = self.dna.get_dashboard(customer_id=customer_id, include_reflection=False)
        query = (issue_text or "").strip() or (dash.issue_history[0].title if dash.issue_history else "general support issue")
        fp = self.fingerprinter.extract_fingerprint(query)
        candidates = self.knowledge.get_candidates(fp.issue_category)
        collective = self.collective.get_collective_intelligence()
        matching_cluster = next(
            (p for p in collective["patterns"] if p["fingerprint_hash"] == fp.fingerprint_hash or p["issue_category"] == fp.issue_category),
            None,
        )

        failed = dash.patterns.repeated_failed_solutions
        temp = dash.patterns.temporary_solutions
        succeeded = dash.patterns.confirmed_successful_solutions

        simulations: list[dict[str, Any]] = []
        for cand in candidates:
            fail_hit = _overlaps(cand.action, failed)
            temp_hit = _overlaps(cand.action, temp)
            succ_hit = _overlaps(cand.action, succeeded)

            evidence: list[str] = []
            if fail_hit:
                evidence.append(f"Customer previously confirmed '{fail_hit}' failed")
            if temp_hit:
                evidence.append(f"Previously helped temporarily before issue returned ('{temp_hit}')")
            if succ_hit:
                evidence.append(f"Previously confirmed effective ('{succ_hit}')")
            similar_cases = matching_cluster["incident_volume"] if matching_cluster else 0
            if similar_cases > 0:
                evidence.append(f"{similar_cases} anonymized internal incident(s) in category {fp.issue_category}")

            simulations.append(
                {
                    "action_id": cand.action_id,
                    "action": cand.action,
                    "action_type": cand.action_type,
                    "why_considered": cand.default_reason,
                    "historical_evidence": evidence or ["No prior failures recorded for this step"],
                    "similar_cases_count": similar_cases,
                    "risk_level": cand.risk_level,
                    "customer_effort": cand.customer_effort,
                    "reversibility": cand.reversibility,
                    "expected_diagnostic_value": round(cand.diagnostic_value, 2),
                    "required_permission": "Explicit customer & staff approval required" if cand.requires_confirmation else "Standard support step",
                    "blocked_by_history": bool(fail_hit),
                    "risk_warning": cand.risk_warning,
                }
            )

        simulations.sort(key=lambda s: (s["blocked_by_history"], s["risk_level"] == "high", -s["expected_diagnostic_value"]))
        return {
            "customer_id": customer_id,
            "query": query,
            "fingerprint": fp.model_dump(),
            "simulations": simulations,
            "note": "Simulated comparison only; does not guarantee outcomes or execute actions automatically.",
        }

    def get_resolution_replay(
        self,
        actor: AuthenticatedActor,
        *,
        customer_id: str,
        issue_id: str | None = None,
    ) -> dict[str, Any]:
        if actor.role != "admin" and actor.customer_id != customer_id:
            raise AuthorizationError("Cannot inspect another customer's Resolution Replay")
        profile = self.customers.get_by_id(customer_id)
        if not profile:
            raise NotFoundError("Customer not found")

        events: list[dict[str, Any]] = []
        issues = self.issues.list_issues_for_customer(customer_id)
        issue_filter = {issue_id} if issue_id else {i["id"] for i in issues}

        for iss in issues:
            if iss["id"] not in issue_filter:
                continue
            events.append(
                {
                    "id": f"rep_iss_{iss['id']}",
                    "timestamp": iss["created_at"],
                    "stage": "issue_reported",
                    "title": f"Issue Reported: {iss['title']}",
                    "detail": f"Category: {iss['category']} • Current Status: {iss['status']}",
                    "issue_id": iss["id"],
                    "outcome": iss["status"],
                }
            )

        msgs = self.db.fetch_all(
            "SELECT * FROM messages WHERE customer_id = ? ORDER BY created_at ASC",
            (customer_id,),
        )
        conv_to_issue = {i["conversation_id"]: i["id"] for i in issues}
        for m in msgs:
            linked_issue = conv_to_issue.get(m["conversation_id"])
            if issue_id and linked_issue != issue_id:
                continue
            is_cust = m["sender_type"] == "customer"
            events.append(
                {
                    "id": f"rep_msg_{m['id']}",
                    "timestamp": m["created_at"],
                    "stage": "customer_interaction" if is_cust else "ai_response",
                    "title": "Customer Message" if is_cust else "AI Support Suggestion",
                    "detail": m["content"][:220],
                    "issue_id": linked_issue,
                    "outcome": "customer_input" if is_cust else "ai_suggested",
                }
            )

        attempts = self.dna.history_tracker.get_customer_attempts(customer_id)
        for att in attempts:
            if issue_id and att.issue_id != issue_id:
                continue
            events.append(
                {
                    "id": f"rep_att_{att.id}",
                    "timestamp": att.updated_at or att.created_at,
                    "stage": "troubleshooting_outcome",
                    "title": f"Attempt: {att.proposed_solution}",
                    "detail": att.customer_feedback or "; ".join(att.evidence[:2]),
                    "issue_id": att.issue_id,
                    "outcome": att.outcome_state.value,
                }
            )

        escs = self.db.fetch_all(
            "SELECT * FROM escalations WHERE customer_id = ? ORDER BY created_at ASC",
            (customer_id,),
        )
        for e in escs:
            if issue_id and e.get("issue_id") != issue_id:
                continue
            events.append(
                {
                    "id": f"rep_esc_{e['id']}",
                    "timestamp": e["updated_at"],
                    "stage": "escalation_handoff",
                    "title": f"Escalation ({e['status']})" + (f" — Agent {e['assigned_agent_name']}" if e.get("assigned_agent_name") else ""),
                    "detail": e["reason"],
                    "issue_id": e.get("issue_id"),
                    "outcome": e["status"],
                }
            )

        prms = self.db.fetch_all(
            "SELECT * FROM promises WHERE customer_id = ? ORDER BY created_at ASC",
            (customer_id,),
        )
        for p in prms:
            if issue_id and p.get("issue_id") != issue_id:
                continue
            events.append(
                {
                    "id": f"rep_prm_{p['id']}",
                    "timestamp": p["created_at"],
                    "stage": "promise",
                    "title": f"Commitment ({p['status']}): {p['promise_text']}",
                    "detail": f"Team: {p['responsible_team']}" + (f" • Due: {p['due_at']}" if p.get("due_at") else ""),
                    "issue_id": p.get("issue_id"),
                    "outcome": p["status"],
                }
            )

        events.sort(key=lambda ev: ev.get("timestamp") or "")
        return {
            "customer_id": customer_id,
            "customer_name": profile["full_name"],
            "issues": issues,
            "events": events,
        }
