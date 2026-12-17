"""Backwards-compatible Hindsight memory module delegating to app.memory."""

from __future__ import annotations

import sys
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.memory.memory import (
    close_shared_memory_client,
    get_customer_bank_id,
    get_memory_client,
)
from app.memory.models import EvidenceSource, MemoryCategory, OutcomeStatus
from app.memory.retention import MemoryRetentionService
from app.memory.retrieval import MemoryRetrievalService


def create_customer_bank(customer_name: str) -> str:
    """Create or reuse customer-specific Hindsight memory bank."""
    bank_id = get_customer_bank_id(customer_name)
    return get_memory_client().ensure_bank(bank_id, display_name=customer_name)


def store_memory(customer_name: str, content: str):
    """Store customer memory while preserving legacy bank ID convention."""
    if not content or not content.strip():
        raise ValueError("Memory content cannot be empty")
    retention = MemoryRetentionService(get_memory_client())
    res = retention.retain_memory_sync(
        customer_name=customer_name,
        content=content,
        category=MemoryCategory.PREVIOUS_CONVERSATION,
        outcome_status=OutcomeStatus.UNKNOWN,
        evidence_source=EvidenceSource.LEGACY_MEMORY,
        allow_duplicate=True,
    )
    return res.get("result")


def retrieve_memory(customer_name: str, query: str) -> str:
    """Retrieve customer-specific memories formatted as a clean bullet list."""
    retrieval = MemoryRetrievalService(get_memory_client())
    ctx = retrieval.retrieve_context_sync(customer_name=customer_name, query=query)
    if ctx.is_empty:
        return "No previous memories found for this customer."
    return "\n".join(f"- {item.text}" for item in ctx.items)


def close_memory_client() -> None:
    """Close shared Hindsight client."""
    close_shared_memory_client()


if __name__ == "__main__":
    try:
        customer = "Alex Morgan"
        memories = retrieve_memory(
            customer,
            "What previous PDF upload problems and failed solutions were recorded for this customer?",
        )
        print("\nRetrieved memories:\n")
        print(memories)
    except Exception as exc:
        print("Hindsight error:", exc)
    finally:
        close_memory_client()
