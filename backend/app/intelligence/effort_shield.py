"""Customer Effort Shield & Observable Frustration Debt Predictor."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from app.database.connection import DatabaseManager
from app.database.repositories import CustomerRepository, IssueAndFeedbackRepository, ResolutionDNARepository


def _hours_since(iso_ts: str | None) -> float:
    if not iso_ts:
        return 0.0
    try:
        dt = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = datetime.now(timezone.utc) - dt
        return max(0.0, delta.total_seconds() / 3600.0)
    except Exception:
        return 0.0


class EffortAndFrustrationEngine:
    """Computes observable customer effort metrics and support-priority frustration debt."""

    def __init__(self, db: DatabaseManager):
        self.db = db
        self.customers = CustomerRepository(db)
        self.issues = IssueAndFeedbackRepository(db)
        self.dna_repo = ResolutionDNARepository(db)

    def evaluate_customer(self, customer_id: str) -> dict[str, Any]:
        profile = self.customers.get_by_id(customer_id) or {}
        prefs = {}
        try:
            prefs = json.loads(profile.get("preferences_json") or "{}")
        except Exception:
            prefs = {}
        env = prefs.get("environment") if isinstance(prefs.get("environment"), dict) else {}
        constraints = []
        try:
            constraints = json.loads(profile.get("constraints_json") or "[]")
        except Exception:
            constraints = []

        total_contacts = int(
            (self.db.fetch_one(
                "SELECT COUNT(*) AS c FROM messages WHERE customer_id = ? AND sender_type = 'customer'",
                (customer_id,),
            ) or {}).get("c", 0)
        )
        attempts = self.dna_repo.list_attempts_for_customer(customer_id)
        failed_steps = [a["proposed_solution"] for a in attempts if a.get("outcome_state") == "failed"]
        relapsed_steps = [a["proposed_solution"] for a in attempts if a.get("outcome_state") == "temporarily_successful" or a.get("issue_returned")]
        completed_steps = [
            a["proposed_solution"]
            for a in attempts
            if a.get("outcome_state") in {"attempted", "failed", "partially_successful", "temporarily_successful", "confirmed_successful"}
        ]
        issues = self.issues.list_issues_for_customer(customer_id)
        unresolved = [i for i in issues if i.get("status") != "resolved"]
        oldest_unresolved_hours = max([_hours_since(i.get("created_at")) for i in unresolved], default=0.0)

        overdue_promises = int(
            (self.db.fetch_one(
                "SELECT COUNT(*) AS c FROM promises WHERE customer_id = ? AND status = 'OVERDUE'",
                (customer_id,),
            ) or {}).get("c", 0)
        )
        negative_fb = int(
            (self.db.fetch_one(
                "SELECT COUNT(*) AS c FROM feedback_events WHERE customer_id = ? AND outcome IN ('failed', 'needs_more_help')",
                (customer_id,),
            ) or {}).get("c", 0)
        )

        # Observable weighted Effort Shield score (0..100)
        effort_score = min(
            100.0,
            round(
                total_contacts * 6.0
                + len(failed_steps) * 14.0
                + len(relapsed_steps) * 12.0
                + len(unresolved) * 8.0
                + min(20.0, oldest_unresolved_hours * 0.4),
                1,
            ),
        )
        # Observable Frustration Debt score (0..100) — strict support priority indicator, never psychological diagnosis
        debt_score = min(
            100.0,
            round(
                len(failed_steps) * 18.0
                + len(relapsed_steps) * 16.0
                + negative_fb * 12.0
                + overdue_promises * 20.0
                + len(unresolved) * 7.0
                + min(18.0, oldest_unresolved_hours * 0.5),
                1,
            ),
        )

        if debt_score >= 60.0:
            priority_tier = "urgent"
        elif debt_score >= 30.0:
            priority_tier = "elevated"
        else:
            priority_tier = "standard"

        known_supplied_facts: list[str] = [f"{k}: {v}" for k, v in env.items()]
        known_supplied_facts.extend([f"Constraint: {c}" for c in constraints])

        evidence_signals: list[str] = []
        if total_contacts > 0:
            evidence_signals.append(f"{total_contacts} customer message(s) recorded")
        if failed_steps:
            evidence_signals.append(f"{len(failed_steps)} confirmed failed step(s)")
        if relapsed_steps:
            evidence_signals.append(f"{len(relapsed_steps)} temporary fix(es) relapsed")
        if overdue_promises:
            evidence_signals.append(f"{overdue_promises} overdue commitment(s)")
        if unresolved:
            evidence_signals.append(f"{len(unresolved)} unresolved issue(s)")

        return {
            "customer_id": customer_id,
            "total_contacts": total_contacts,
            "completed_steps_count": len(completed_steps),
            "failed_attempts_count": len(failed_steps),
            "relapsed_attempts_count": len(relapsed_steps),
            "unresolved_issues_count": len(unresolved),
            "oldest_unresolved_hours": round(oldest_unresolved_hours, 1),
            "overdue_promises_count": overdue_promises,
            "negative_feedback_count": negative_fb,
            "effort_score": effort_score,
            "frustration_debt_score": debt_score,
            "priority_tier": priority_tier,
            "escalation_suggested": debt_score >= 55.0 or len(failed_steps) >= 3,
            "avoid_repeating_steps": list(dict.fromkeys(failed_steps + relapsed_steps))[:8],
            "already_supplied_info": known_supplied_facts[:8],
            "evidence_signals": evidence_signals,
        }

    def to_prompt_context(self, metrics: dict[str, Any]) -> str:
        parts = [
            f"effort_score={metrics['effort_score']}/100",
            f"frustration_debt={metrics['frustration_debt_score']}/100 ({metrics['priority_tier']})",
            f"failed_steps={metrics['failed_attempts_count']}",
        ]
        if metrics.get("already_supplied_info"):
            parts.append("already_supplied=[" + ", ".join(metrics["already_supplied_info"][:5]) + "]")
        if metrics.get("avoid_repeating_steps"):
            parts.append("do_not_repeat=[" + "; ".join(metrics["avoid_repeating_steps"][:4]) + "]")
        return " | ".join(parts)
