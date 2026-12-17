"""Troubleshooting History Analyzer and 8-state Resolution Outcome Tracker."""

from __future__ import annotations

import json
from typing import Any, List, Optional

from app.database.connection import DatabaseManager
from app.database.repositories import ResolutionDNARepository, new_id
from app.resolution_dna.models import AttemptOutcomeState, TroubleshootingAttemptRecord

_FEEDBACK_TO_OUTCOME_STATE: dict[str, AttemptOutcomeState] = {
    "successful": AttemptOutcomeState.CONFIRMED_SUCCESSFUL,
    "failed": AttemptOutcomeState.FAILED,
    "attempted": AttemptOutcomeState.ATTEMPTED,
    "partially_successful": AttemptOutcomeState.PARTIALLY_SUCCESSFUL,
    "temporarily_successful": AttemptOutcomeState.TEMPORARILY_SUCCESSFUL,
    "not_tried": AttemptOutcomeState.UNKNOWN,
    "needs_more_help": AttemptOutcomeState.FAILED,
}


def row_to_attempt_record(row: dict[str, Any]) -> TroubleshootingAttemptRecord:
    try:
        state = AttemptOutcomeState(row.get("outcome_state") or "suggested")
    except ValueError:
        state = AttemptOutcomeState.UNKNOWN
    try:
        env = json.loads(row.get("environment_json") or "{}")
    except Exception:
        env = {}
    try:
        ev = json.loads(row.get("evidence_json") or "[]")
    except Exception:
        ev = []
    risk = str(row.get("risk_level") or "low").lower()
    if risk not in {"low", "medium", "high"}:
        risk = "low"

    return TroubleshootingAttemptRecord(
        id=row["id"],
        customer_id=row["customer_id"],
        issue_id=row["issue_id"],
        ticket_id=row["ticket_id"],
        recommendation_id=row.get("recommendation_id"),
        fingerprint_id=row.get("fingerprint_id"),
        proposed_solution=row["proposed_solution"],
        actual_action_performed=row.get("actual_action_performed"),
        environment=env if isinstance(env, dict) else {},
        expected_outcome=row.get("expected_outcome"),
        customer_feedback=row.get("customer_feedback"),
        outcome_state=state,
        evidence=[str(x) for x in ev] if isinstance(ev, list) else [],
        confidence=float(row.get("confidence") or 0.5),
        risk_level=risk,  # type: ignore[arg-type]
        requires_confirmation=bool(row.get("requires_confirmation", 0)),
        issue_returned=bool(row.get("issue_returned", 0)),
        superseded_by=row.get("superseded_by"),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class TroubleshootingHistoryTracker:
    """Tracks troubleshooting proposals, performed actions, outcomes, and relapses."""

    def __init__(self, db: DatabaseManager):
        self.db = db
        self.repo = ResolutionDNARepository(db)

    def record_suggested_attempt(
        self,
        *,
        customer_id: str,
        issue_id: str,
        ticket_id: str,
        recommendation_id: str | None,
        fingerprint_id: str | None,
        proposed_solution: str,
        environment: dict[str, str] | None = None,
        expected_outcome: str | None = None,
        evidence: list[str] | None = None,
        confidence: float = 0.5,
        risk_level: str = "low",
        requires_confirmation: bool = False,
        idempotency_key: str | None = None,
    ) -> tuple[TroubleshootingAttemptRecord, bool]:
        row, duplicate = self.repo.create_or_get_attempt(
            attempt_id=new_id("att"),
            customer_id=customer_id,
            issue_id=issue_id,
            ticket_id=ticket_id,
            recommendation_id=recommendation_id,
            fingerprint_id=fingerprint_id,
            proposed_solution=proposed_solution,
            environment=environment,
            expected_outcome=expected_outcome,
            outcome_state=AttemptOutcomeState.SUGGESTED.value,
            evidence=evidence or ["AI recommendation generated"],
            confidence=confidence,
            risk_level=risk_level,
            requires_confirmation=requires_confirmation,
            issue_returned=False,
            idempotency_key=idempotency_key,
        )
        return row_to_attempt_record(row), duplicate

    def update_from_feedback(
        self,
        *,
        recommendation_id: str,
        feedback_outcome: str,
        customer_statement: Optional[str] = None,
        actual_action_performed: Optional[str] = None,
    ) -> Optional[TroubleshootingAttemptRecord]:
        mapped = _FEEDBACK_TO_OUTCOME_STATE.get(feedback_outcome, AttemptOutcomeState.UNKNOWN)
        evidence_note = (
            f"Customer feedback ({feedback_outcome}): {customer_statement}"
            if customer_statement
            else f"Customer explicitly reported outcome: {feedback_outcome}"
        )
        updated = self.repo.update_attempt_outcome(
            recommendation_id=recommendation_id,
            outcome_state=mapped.value,
            customer_feedback=customer_statement,
            actual_action_performed=actual_action_performed,
            evidence_item=evidence_note,
        )
        return row_to_attempt_record(updated) if updated else None

    def mark_issue_relapsed(self, *, customer_id: str, prior_issue_id: str, note: str) -> int:
        """Convert prior confirmed_successful attempts on a returned issue into temporarily_successful."""
        return self.repo.mark_issue_attempts_returned(customer_id, prior_issue_id, note)

    def get_customer_attempts(self, customer_id: str) -> List[TroubleshootingAttemptRecord]:
        rows = self.repo.list_attempts_for_customer(customer_id)
        return [row_to_attempt_record(r) for r in rows]
