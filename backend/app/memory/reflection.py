"""On-demand Hindsight memory reflection for complex issues and history synthesis."""

from __future__ import annotations

from typing import Any

from app.core.exceptions import ConfigurationError, MemoryServiceError
from app.core.logging import get_logger
from app.memory.memory import HindsightMemoryClient, get_memory_client, resolve_bank_id
from app.memory.models import ReflectionSummary

logger = get_logger("memory.reflection")

_REFLECTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary_text": {"type": "string"},
        "recurring_problems": {"type": "array", "items": {"type": "string"}},
        "attempted_solutions": {"type": "array", "items": {"type": "string"}},
        "confirmed_failures": {"type": "array", "items": {"type": "string"}},
        "confirmed_successes": {"type": "array", "items": {"type": "string"}},
        "unresolved_issues": {"type": "array", "items": {"type": "string"}},
        "customer_preferences": {"type": "array", "items": {"type": "string"}},
        "patterns": {"type": "array", "items": {"type": "string"}},
        "missing_information": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "summary_text",
        "recurring_problems",
        "confirmed_failures",
        "confirmed_successes",
        "unresolved_issues",
    ],
}

_REFLECTION_PROMPT = (
    "Synthesize this customer's support history strictly from verified memory records. "
    "CRITICAL EVIDENCE RULES: "
    "1. Strictly separate CUSTOMER CONFIRMED outcomes (success, failure, attempted) from AI GENERATED SUGGESTIONS. "
    "2. Never treat an AI suggestion as an attempted or completed customer action. "
    "3. Identify recurring problems, confirmed failed solutions, confirmed successful solutions, "
    "unresolved issues, customer preferences, cross-interaction patterns, and missing diagnostic information. "
    "4. Do not invent facts that are absent from the memories."
)


def _as_str_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(v).strip() for v in value if isinstance(v, (str, int, float)) and str(v).strip()]


def _parse_reflect_response(
    bank_id: str,
    customer_id: str | None,
    response: Any,
) -> ReflectionSummary:
    structured = getattr(response, "structured_output", None)
    raw_text = str(getattr(response, "text", "") or "").strip()
    based_on = getattr(response, "based_on", None)
    evidence_count = 0
    if based_on is not None:
        memories = getattr(based_on, "memories", None)
        if isinstance(memories, list):
            evidence_count = len(memories)

    if isinstance(structured, dict):
        return ReflectionSummary(
            bank_id=bank_id,
            customer_id=customer_id,
            available=True,
            summary_text=str(structured.get("summary_text") or raw_text),
            recurring_problems=_as_str_list(structured.get("recurring_problems")),
            attempted_solutions=_as_str_list(structured.get("attempted_solutions")),
            confirmed_failures=_as_str_list(structured.get("confirmed_failures")),
            confirmed_successes=_as_str_list(structured.get("confirmed_successes")),
            unresolved_issues=_as_str_list(structured.get("unresolved_issues")),
            customer_preferences=_as_str_list(structured.get("customer_preferences")),
            patterns=_as_str_list(structured.get("patterns")),
            missing_information=_as_str_list(structured.get("missing_information")),
            evidence_count=evidence_count,
        )

    return ReflectionSummary(
        bank_id=bank_id,
        customer_id=customer_id,
        available=True,
        summary_text=raw_text or "No historical reflection summary available.",
        evidence_count=evidence_count,
    )


class MemoryReflectionService:
    """Runs Hindsight reflect selectively for complex issues, escalations, and customer summaries."""

    def __init__(self, client: HindsightMemoryClient | None = None):
        self._client = client or get_memory_client()

    async def areflect_customer_history(
        self,
        *,
        bank_id: str | None = None,
        customer_name: str | None = None,
        customer_id: str | None = None,
        focus_query: str | None = None,
        budget: str = "low",
    ) -> ReflectionSummary:
        resolved_bank = resolve_bank_id(bank_id=bank_id, customer_name=customer_name)
        query = _REFLECTION_PROMPT
        if focus_query and focus_query.strip():
            query = f"{query}\n\nFocus area: {focus_query.strip()}"

        try:
            response = await self._client.areflect(
                resolved_bank,
                query=query,
                budget=budget,
                response_schema=_REFLECTION_SCHEMA,
                include_facts=True,
            )
            return _parse_reflect_response(resolved_bank, customer_id, response)
        except (ConfigurationError, MemoryServiceError) as exc:
            logger.warning(
                "Hindsight reflection unavailable",
                extra={"extra_fields": {"bank_id": resolved_bank, "error": str(exc)}},
            )
            return ReflectionSummary(
                bank_id=resolved_bank,
                customer_id=customer_id,
                available=False,
                error_message="Memory reflection is temporarily unavailable.",
            )
        except Exception as exc:
            logger.warning(
                "Unexpected error during memory reflection",
                extra={"extra_fields": {"bank_id": resolved_bank, "error": str(exc)}},
            )
            return ReflectionSummary(
                bank_id=resolved_bank,
                customer_id=customer_id,
                available=False,
                error_message="Memory reflection encountered an unexpected error.",
            )

    def reflect_customer_history_sync(
        self,
        *,
        bank_id: str | None = None,
        customer_name: str | None = None,
        customer_id: str | None = None,
        focus_query: str | None = None,
        budget: str = "low",
    ) -> ReflectionSummary:
        resolved_bank = resolve_bank_id(bank_id=bank_id, customer_name=customer_name)
        query = _REFLECTION_PROMPT
        if focus_query and focus_query.strip():
            query = f"{query}\n\nFocus area: {focus_query.strip()}"
        try:
            response = self._client.reflect(
                resolved_bank,
                query=query,
                budget=budget,
                response_schema=_REFLECTION_SCHEMA,
                include_facts=True,
            )
            return _parse_reflect_response(resolved_bank, customer_id, response)
        except (ConfigurationError, MemoryServiceError) as exc:
            logger.warning(
                "Hindsight reflection unavailable (sync)",
                extra={"extra_fields": {"bank_id": resolved_bank, "error": str(exc)}},
            )
            return ReflectionSummary(
                bank_id=resolved_bank,
                customer_id=customer_id,
                available=False,
                error_message="Memory reflection is temporarily unavailable.",
            )
        except Exception as exc:
            logger.warning(
                "Unexpected error during sync memory reflection",
                extra={"extra_fields": {"bank_id": resolved_bank, "error": str(exc)}},
            )
            return ReflectionSummary(
                bank_id=resolved_bank,
                customer_id=customer_id,
                available=False,
                error_message="Memory reflection encountered an unexpected error.",
            )
