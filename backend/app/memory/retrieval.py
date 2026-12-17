"""Evidence-aware memory retrieval and legacy memory normalization."""

from __future__ import annotations

import re
from typing import Any

from app.core.config import Settings, get_settings
from app.core.exceptions import ConfigurationError, MemoryServiceError
from app.core.logging import get_logger
from app.memory.memory import (
    HindsightMemoryClient,
    get_memory_client,
    is_bank_not_found_error,
    resolve_bank_id,
)
from app.memory.models import (
    EvidenceSource,
    MemoryCategory,
    MemoryItemRecord,
    OutcomeStatus,
    RetrievedMemoryContext,
)

logger = get_logger("memory.retrieval")


def _extract_field(text: str, label: str) -> str | None:
    pattern = re.compile(rf"^{re.escape(label)}:\s*(.+)$", re.IGNORECASE | re.MULTILINE)
    match = pattern.search(text)
    if match:
        return match.group(1).strip()
    # Check multiline label:\nvalue style used in legacy format
    multiline = re.compile(rf"^{re.escape(label)}:\s*\n(.+)$", re.IGNORECASE | re.MULTILINE)
    m2 = multiline.search(text)
    return m2.group(1).strip() if m2 else None


def _classify_memory_record(raw: Any, customer_id: str | None) -> MemoryItemRecord | None:
    text = getattr(raw, "text", None)
    if not isinstance(text, str) or not text.strip():
        return None

    metadata = getattr(raw, "metadata", None) or {}
    if not isinstance(metadata, dict):
        metadata = {}
    meta_cust_id = metadata.get("customer_id")
    if customer_id and meta_cust_id and str(meta_cust_id) != str(customer_id):
        logger.warning(
            "Filtered cross-customer memory record during retrieval",
            extra={"extra_fields": {"expected_customer_id": customer_id, "record_customer_id": str(meta_cust_id)}},
        )
        return None
    tags = list(getattr(raw, "tags", None) or [])
    upper_text = text.upper()

    # Determine outcome status from metadata first, then tags, then explicit text markers
    outcome_status = OutcomeStatus.UNKNOWN
    raw_outcome = metadata.get("outcome_status")
    if raw_outcome:
        try:
            outcome_status = OutcomeStatus(raw_outcome)
        except ValueError:
            outcome_status = OutcomeStatus.UNKNOWN

    if outcome_status == OutcomeStatus.UNKNOWN:
        for tag in tags:
            if tag.startswith("outcome:"):
                try:
                    outcome_status = OutcomeStatus(tag.split(":", 1)[1])
                    break
                except ValueError:
                    pass

    if outcome_status == OutcomeStatus.UNKNOWN:
        context_str = str(getattr(raw, "context", None) or "").upper()
        combined_upper = f"{upper_text}\n{context_str}"

        # Check unconfirmed AI-suggestion markers FIRST so disclaimers like
        # "not confirmed as attempted, failed or successful" never trigger confirmed buckets.
        is_ai_suggestion_text = any(
            marker in combined_upper
            for marker in (
                "INTERACTION TYPE: AI GENERATED SUPPORT RESPONSE",
                "AI_SUGGESTED",
                "RECOMMENDATIONS ONLY",
                "NO TROUBLESHOOTING ACTION HAS BEEN CONFIRMED",
                "DO NOT CLASSIFY AI SUGGESTIONS AS CUSTOMER OUTCOMES",
                "RECALLDESK SUGGESTED",
                "AI SUGGESTED",
                "AI RECOMMENDED",
                "THE AI SUPPORT AGENT INSTRUCTED",
                "THE ASSISTANT SUGGESTED",
                "THE ASSISTANT REQUESTED",
                "NO TROUBLESHOOTING STEPS HAVE BEEN ATTEMPTED",
            )
        )
        if is_ai_suggestion_text:
            outcome_status = OutcomeStatus.AI_SUGGESTED
        elif any(
            marker in combined_upper
            for marker in (
                "CUSTOMER CONFIRMED FAILURE",
                "CONFIRMED THE FAILURE",
                "EXPLICITLY CONFIRMED THAT THE SOLUTION DID NOT RESOLVE",
                "EXPLICITLY CONFIRMED THE FAILURE",
                "DID NOT RESOLVE",
                "DID NOT SOLVE",
                "FAILED TO RESOLVE",
                "FAILED TO FIX",
                "SOLUTION FAILED",
                "PASSWORD FAILED",
                "RESET FAILED",
                "WITHOUT SUCCESS",
                "DESPITE RESETTING",
                "STILL CANNOT LOG IN",
                "STILL CAN'T LOG IN",
                "DID NOT WORK",
                "DIDN'T WORK",
                "UNSUCCESSFUL",
            )
        ):
            outcome_status = OutcomeStatus.FAILED
        elif any(
            marker in combined_upper
            for marker in (
                "CUSTOMER CONFIRMED SUCCESS",
                "EXPLICITLY CONFIRMED THAT THE SOLUTION RESOLVED",
                "RESOLVED THE ISSUE",
                "SOLVED THE ISSUE",
                "SOLVED THE PROBLEM",
                "WORKED SUCCESSFULLY",
                "CONFIRMED SUCCESS",
            )
        ):
            outcome_status = OutcomeStatus.SUCCESSFUL
        elif "CUSTOMER CONFIRMED ATTEMPTED" in combined_upper or "CONFIRMED ATTEMPTING" in combined_upper:
            outcome_status = OutcomeStatus.ATTEMPTED
        elif "CUSTOMER CONFIRMED NOT TRIED" in combined_upper or "NOT TRIED THIS YET" in combined_upper:
            outcome_status = OutcomeStatus.NOT_TRIED
        elif "CUSTOMER NEEDS MORE HELP" in combined_upper or "NEEDS MORE HELP" in combined_upper:
            outcome_status = OutcomeStatus.NEEDS_MORE_HELP

    # Determine category
    category = MemoryCategory.PREVIOUS_CONVERSATION
    raw_cat = metadata.get("category")
    if raw_cat:
        try:
            category = MemoryCategory(raw_cat)
        except ValueError:
            category = MemoryCategory.PREVIOUS_CONVERSATION
    else:
        if outcome_status == OutcomeStatus.FAILED:
            category = MemoryCategory.CONFIRMED_FAILURE
        elif outcome_status == OutcomeStatus.SUCCESSFUL:
            category = MemoryCategory.CONFIRMED_SUCCESS
        elif outcome_status == OutcomeStatus.ATTEMPTED:
            category = MemoryCategory.CONFIRMED_ATTEMPT
        elif outcome_status == OutcomeStatus.AI_SUGGESTED:
            category = MemoryCategory.TROUBLESHOOTING_SUGGESTION
        elif "PREFERENCE" in upper_text:
            category = MemoryCategory.CUSTOMER_IDENTITY_PREFERENCE
        elif "CONSTRAINT" in upper_text:
            category = MemoryCategory.IMPORTANT_CONSTRAINT
        elif "UNRESOLVED" in upper_text:
            category = MemoryCategory.UNRESOLVED_PROBLEM

    # Evidence source & confirmation status
    evidence_source = EvidenceSource.LEGACY_MEMORY
    raw_source = metadata.get("evidence_source")
    if raw_source:
        try:
            evidence_source = EvidenceSource(raw_source)
        except ValueError:
            pass
    elif "MEMORY TYPE: CUSTOMER CONFIRMED FEEDBACK" in upper_text:
        evidence_source = EvidenceSource.CUSTOMER_FEEDBACK
    elif outcome_status == OutcomeStatus.AI_SUGGESTED:
        evidence_source = EvidenceSource.AI_AGENT

    is_confirmed = outcome_status in {
        OutcomeStatus.FAILED,
        OutcomeStatus.SUCCESSFUL,
        OutcomeStatus.ATTEMPTED,
        OutcomeStatus.NOT_TRIED,
        OutcomeStatus.NEEDS_MORE_HELP,
    } or evidence_source == EvidenceSource.CUSTOMER_FEEDBACK

    suggested_solution = _extract_field(text, "SOLUTION") or _extract_field(text, "RECOMMENDED NEXT ACTION")
    customer_statement = _extract_field(text, "CUSTOMER STATEMENT")
    if customer_statement == "No exact statement provided.":
        customer_statement = None

    scores_obj = getattr(raw, "scores", None)
    final_score = getattr(scores_obj, "final", None) if scores_obj is not None else None

    explicitly_stated = str(metadata.get("explicitly_stated", "")).lower() == "true" or any(
        marker in upper_text
        for marker in (
            "STATED BY CUSTOMER",
            "CUSTOMER BUDGET",
            "EXPLICIT PREFERENCE",
            "MEMORY TYPE: CUSTOMER CONFIRMED FEEDBACK",
        )
    )
    verification_status = str(metadata.get("verification_status") or "").strip()
    if not verification_status:
        if outcome_status in {OutcomeStatus.FAILED, OutcomeStatus.SUCCESSFUL, OutcomeStatus.ATTEMPTED}:
            verification_status = "confirmed_feedback"
        elif explicitly_stated:
            verification_status = "explicit_customer_fact"
        elif outcome_status == OutcomeStatus.AI_SUGGESTED:
            verification_status = "ai_suggestion"
        else:
            verification_status = "unverified"

    evidence_quality = str(metadata.get("evidence_quality") or "").strip()
    if not evidence_quality:
        if verification_status in {"confirmed_feedback", "explicit_customer_fact"}:
            evidence_quality = "high"
        elif evidence_source == EvidenceSource.CUSTOMER_STATEMENT:
            evidence_quality = "medium"
        else:
            evidence_quality = "low"

    conv_id = metadata.get("source_conversation_id") or metadata.get("conversation_id")
    return MemoryItemRecord(
        memory_id=str(getattr(raw, "id", "") or ""),
        text=text.strip(),
        category=category,
        outcome_status=outcome_status,
        evidence_source=evidence_source,
        is_customer_confirmed=is_confirmed,
        explicitly_stated=explicitly_stated,
        verification_status=verification_status,
        evidence_quality=evidence_quality,
        customer_id=meta_cust_id or customer_id,
        issue_id=metadata.get("issue_id"),
        conversation_id=conv_id,
        source_conversation_id=conv_id,
        source_message_id=metadata.get("source_message_id"),
        recommendation_id=metadata.get("recommendation_id"),
        suggested_solution=suggested_solution,
        customer_statement=customer_statement,
        timestamp=metadata.get("recorded_at") or getattr(raw, "mentioned_at", None) or getattr(raw, "occurred_start", None),
        tags=tags,
        metadata={str(k): str(v) for k, v in metadata.items()},
        score=float(final_score) if isinstance(final_score, (int, float)) else None,
    )


def _bucket_records(
    bank_id: str,
    customer_id: str | None,
    records: list[MemoryItemRecord],
) -> RetrievedMemoryContext:
    seen_texts: set[str] = set()
    unique_records: list[MemoryItemRecord] = []
    for rec in records:
        key = " ".join(rec.text.split())
        if key in seen_texts:
            continue
        seen_texts.add(key)
        unique_records.append(rec)

    ctx = RetrievedMemoryContext(bank_id=bank_id, customer_id=customer_id, available=True, items=unique_records)
    for rec in unique_records:
        if rec.outcome_status == OutcomeStatus.FAILED or rec.category == MemoryCategory.CONFIRMED_FAILURE:
            ctx.confirmed_failures.append(rec)
        elif rec.outcome_status == OutcomeStatus.SUCCESSFUL or rec.category == MemoryCategory.CONFIRMED_SUCCESS:
            ctx.confirmed_successes.append(rec)
        elif rec.outcome_status == OutcomeStatus.ATTEMPTED or rec.category == MemoryCategory.CONFIRMED_ATTEMPT:
            ctx.confirmed_attempts.append(rec)
        elif rec.outcome_status == OutcomeStatus.AI_SUGGESTED or rec.category == MemoryCategory.TROUBLESHOOTING_SUGGESTION:
            ctx.ai_suggestions.append(rec)
        elif rec.category == MemoryCategory.UNRESOLVED_PROBLEM or rec.outcome_status == OutcomeStatus.NEEDS_MORE_HELP:
            ctx.unresolved_issues.append(rec)
        elif rec.category == MemoryCategory.CUSTOMER_IDENTITY_PREFERENCE:
            ctx.preferences.append(rec)
        elif rec.category == MemoryCategory.IMPORTANT_CONSTRAINT:
            ctx.constraints.append(rec)
    return ctx


class MemoryRetrievalService:
    """Retrieves relevant customer-isolated memories from Hindsight and separates outcomes from suggestions."""

    def __init__(self, client: HindsightMemoryClient | None = None, settings: Settings | None = None):
        self._settings = settings or get_settings()
        self._client = client or get_memory_client()

    @staticmethod
    def _build_query(
        customer_label: str,
        issue_query: str,
        prior_context_hint: str | None = None,
    ) -> str:
        hint_line = (
            f"\nRelated prior ticket context: {' '.join(prior_context_hint.split())[:280]}"
            if prior_context_hint and prior_context_hint.strip()
            else ""
        )
        return (
            f"Customer: {customer_label}\n"
            f"Current issue or inquiry: {issue_query.strip()}{hint_line}\n"
            "Retrieve relevant previous issues, customer-confirmed failed solutions, "
            "customer-confirmed successful solutions, attempted steps, unresolved issues, "
            "and customer preferences."
        )

    async def aretrieve_context(
        self,
        *,
        bank_id: str | None = None,
        customer_name: str | None = None,
        customer_id: str | None = None,
        query: str,
        prior_context_hint: str | None = None,
        max_tokens: int | None = None,
        tags: list[str] | None = None,
    ) -> RetrievedMemoryContext:
        resolved_bank = resolve_bank_id(bank_id=bank_id, customer_name=customer_name)
        label = customer_name or customer_id or resolved_bank
        full_query = self._build_query(label, query, prior_context_hint=prior_context_hint)
        token_limit = max_tokens or self._settings.hindsight_recall_max_tokens

        try:
            response = await self._client.arecall(
                resolved_bank,
                query=full_query,
                max_tokens=token_limit,
                budget="mid",
                tags=tags,
            )
        except ConfigurationError as exc:
            logger.error("Hindsight unconfigured during retrieval", extra={"extra_fields": {"bank_id": resolved_bank}})
            return RetrievedMemoryContext(
                bank_id=resolved_bank,
                customer_id=customer_id,
                available=False,
                error_message=str(exc),
            )
        except MemoryServiceError as exc:
            if is_bank_not_found_error(exc):
                try:
                    await self._client.aensure_bank(resolved_bank, display_name=customer_name or customer_id)
                except Exception:
                    pass
                return RetrievedMemoryContext(
                    bank_id=resolved_bank,
                    customer_id=customer_id,
                    available=True,
                )
            logger.warning(
                "Hindsight unavailable during retrieval",
                extra={"extra_fields": {"bank_id": resolved_bank, "error": str(exc)}},
            )
            return RetrievedMemoryContext(
                bank_id=resolved_bank,
                customer_id=customer_id,
                available=False,
                error_message="Memory retrieval is temporarily unavailable.",
            )
        except Exception as exc:
            logger.warning(
                "Unexpected error during memory retrieval",
                extra={"extra_fields": {"bank_id": resolved_bank, "error": str(exc)}},
            )
            return RetrievedMemoryContext(
                bank_id=resolved_bank,
                customer_id=customer_id,
                available=False,
                error_message="Memory retrieval encountered an unexpected error.",
            )

        raw_results = getattr(response, "results", None) or []
        parsed: list[MemoryItemRecord] = []
        for item in raw_results:
            rec = _classify_memory_record(item, customer_id)
            if rec is not None:
                parsed.append(rec)

        return _bucket_records(resolved_bank, customer_id, parsed)

    def retrieve_context_sync(
        self,
        *,
        bank_id: str | None = None,
        customer_name: str | None = None,
        customer_id: str | None = None,
        query: str,
        prior_context_hint: str | None = None,
        max_tokens: int | None = None,
        tags: list[str] | None = None,
    ) -> RetrievedMemoryContext:
        resolved_bank = resolve_bank_id(bank_id=bank_id, customer_name=customer_name)
        label = customer_name or customer_id or resolved_bank
        full_query = self._build_query(label, query, prior_context_hint=prior_context_hint)
        token_limit = max_tokens or self._settings.hindsight_recall_max_tokens

        try:
            response = self._client.recall(
                resolved_bank,
                query=full_query,
                max_tokens=token_limit,
                budget="mid",
                tags=tags,
            )
        except ConfigurationError as exc:
            logger.error("Hindsight unconfigured during sync retrieval", extra={"extra_fields": {"bank_id": resolved_bank}})
            return RetrievedMemoryContext(
                bank_id=resolved_bank,
                customer_id=customer_id,
                available=False,
                error_message=str(exc),
            )
        except MemoryServiceError as exc:
            if is_bank_not_found_error(exc):
                try:
                    self._client.ensure_bank(resolved_bank, display_name=customer_name or customer_id)
                except Exception:
                    pass
                return RetrievedMemoryContext(
                    bank_id=resolved_bank,
                    customer_id=customer_id,
                    available=True,
                )
            logger.warning(
                "Hindsight unavailable during sync retrieval",
                extra={"extra_fields": {"bank_id": resolved_bank, "error": str(exc)}},
            )
            return RetrievedMemoryContext(
                bank_id=resolved_bank,
                customer_id=customer_id,
                available=False,
                error_message="Memory retrieval is temporarily unavailable.",
            )
        except Exception as exc:
            logger.warning(
                "Unexpected error during sync memory retrieval",
                extra={"extra_fields": {"bank_id": resolved_bank, "error": str(exc)}},
            )
            return RetrievedMemoryContext(
                bank_id=resolved_bank,
                customer_id=customer_id,
                available=False,
                error_message="Memory retrieval encountered an unexpected error.",
            )

        raw_results = getattr(response, "results", None) or []
        parsed: list[MemoryItemRecord] = []
        for item in raw_results:
            rec = _classify_memory_record(item, customer_id)
            if rec is not None:
                parsed.append(rec)
        return _bucket_records(resolved_bank, customer_id, parsed)
