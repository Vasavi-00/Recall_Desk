"""Backwards-compatible feedback recording delegating to app.memory.retention."""

from __future__ import annotations

import sys
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.memory.memory import close_shared_memory_client, get_memory_client
from app.memory.models import EvidenceSource, MemoryCategory, OutcomeStatus
from app.memory.retention import MemoryRetentionService

VALID_OUTCOMES = {
    "successful",
    "failed",
    "attempted",
    "not_tried",
    "needs_more_help",
}

_OUTCOME_TO_CATEGORY = {
    OutcomeStatus.SUCCESSFUL: MemoryCategory.CONFIRMED_SUCCESS,
    OutcomeStatus.FAILED: MemoryCategory.CONFIRMED_FAILURE,
    OutcomeStatus.ATTEMPTED: MemoryCategory.CONFIRMED_ATTEMPT,
    OutcomeStatus.NOT_TRIED: MemoryCategory.PREVIOUS_CONVERSATION,
    OutcomeStatus.NEEDS_MORE_HELP: MemoryCategory.UNRESOLVED_PROBLEM,
}

_OUTCOME_LABELS = {
    OutcomeStatus.SUCCESSFUL: "CUSTOMER CONFIRMED SUCCESS",
    OutcomeStatus.FAILED: "CUSTOMER CONFIRMED FAILURE",
    OutcomeStatus.ATTEMPTED: "CUSTOMER CONFIRMED ATTEMPTED",
    OutcomeStatus.NOT_TRIED: "CUSTOMER CONFIRMED NOT TRIED",
    OutcomeStatus.NEEDS_MORE_HELP: "CUSTOMER NEEDS MORE HELP",
}


def record_feedback(
    customer_name: str,
    solution: str,
    outcome: str,
    issue: str = "General support issue",
    customer_statement: str | None = None,
) -> str:
    """Record explicit customer-confirmed feedback into the customer's Hindsight bank."""
    if not customer_name or not customer_name.strip():
        raise ValueError("Customer name is required")
    if not solution or not solution.strip():
        raise ValueError("Solution is required")

    normalized = outcome.lower().strip()
    if normalized not in VALID_OUTCOMES:
        raise ValueError("Outcome must be successful, failed, attempted, not_tried, or needs_more_help")

    outcome_status = OutcomeStatus(normalized)
    retention = MemoryRetentionService(get_memory_client())
    content = retention.format_feedback_memory(
        customer_label=customer_name.strip(),
        customer_id=None,
        conversation_id=None,
        issue_id=None,
        recommendation_id=None,
        issue=issue,
        solution=solution,
        outcome_status=outcome_status,
        customer_statement=customer_statement,
        timestamp=retention._now_iso(),
    )
    retention.retain_memory_sync(
        customer_name=customer_name.strip(),
        content=content,
        category=_OUTCOME_TO_CATEGORY[outcome_status],
        outcome_status=outcome_status,
        evidence_source=EvidenceSource.CUSTOMER_FEEDBACK,
        allow_duplicate=False,
    )
    return _OUTCOME_LABELS[outcome_status]


if __name__ == "__main__":
    try:
        status = record_feedback(
            customer_name="Sarah Lee",
            issue="Unable to log into account",
            solution="Resetting the account password",
            outcome="failed",
            customer_statement="I reset my password, but I still cannot log in.",
        )
        print(f"\nFeedback recorded: {status}")
    except Exception as exc:
        print("Feedback error:", exc)
    finally:
        close_shared_memory_client()
