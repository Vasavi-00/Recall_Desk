"""Structured, evidence-aware memory retention for Hindsight."""

from __future__ import annotations

import hashlib
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any

from app.core.logging import get_logger
from app.memory.memory import HindsightMemoryClient, get_memory_client, resolve_bank_id
from app.memory.models import EvidenceSource, MemoryCategory, OutcomeStatus

logger = get_logger("memory.retention")


class MemoryRetentionService:
    """Retains categorized, evidence-labeled memories into customer-isolated Hindsight banks."""

    def __init__(self, client: HindsightMemoryClient | None = None, dedup_cache_size: int = 512):
        self._client = client or get_memory_client()
        self._dedup_cache_size = dedup_cache_size
        self._recent_fingerprints: OrderedDict[str, str] = OrderedDict()

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(timezone.utc).isoformat()

    def _compute_fingerprint(
        self,
        *,
        bank_id: str,
        category: MemoryCategory,
        outcome_status: OutcomeStatus,
        content: str,
        recommendation_id: str | None,
    ) -> str:
        normalized = " ".join(content.strip().lower().split())
        raw = f"{bank_id}|{category.value}|{outcome_status.value}|{recommendation_id or ''}|{normalized}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _is_duplicate(self, fingerprint: str) -> bool:
        return fingerprint in self._recent_fingerprints

    def _record_fingerprint(self, fingerprint: str, timestamp: str) -> None:
        self._recent_fingerprints[fingerprint] = timestamp
        self._recent_fingerprints.move_to_end(fingerprint)
        while len(self._recent_fingerprints) > self._dedup_cache_size:
            self._recent_fingerprints.popitem(last=False)

    @staticmethod
    def _build_metadata(
        *,
        customer_id: str | None,
        category: MemoryCategory,
        outcome_status: OutcomeStatus,
        evidence_source: EvidenceSource,
        timestamp: str,
        issue_id: str | None = None,
        conversation_id: str | None = None,
        source_message_id: str | None = None,
        recommendation_id: str | None = None,
        issue_category: str | None = None,
        verification_status: str | None = None,
        evidence_quality: str | None = None,
        explicitly_stated: bool = False,
    ) -> dict[str, str]:
        meta: dict[str, str] = {
            "category": category.value,
            "outcome_status": outcome_status.value,
            "evidence_source": evidence_source.value,
            "recorded_at": timestamp,
            "explicitly_stated": "true" if explicitly_stated else "false",
        }
        if verification_status:
            meta["verification_status"] = verification_status
        elif evidence_source == EvidenceSource.CUSTOMER_FEEDBACK:
            meta["verification_status"] = "confirmed_feedback"
        elif evidence_source == EvidenceSource.CUSTOMER_STATEMENT and explicitly_stated:
            meta["verification_status"] = "explicit_customer_fact"
        elif evidence_source == EvidenceSource.AI_AGENT:
            meta["verification_status"] = "ai_suggestion"
        else:
            meta["verification_status"] = "unverified"

        if evidence_quality:
            meta["evidence_quality"] = evidence_quality
        elif meta["verification_status"] in {"confirmed_feedback", "explicit_customer_fact"}:
            meta["evidence_quality"] = "high"
        elif evidence_source == EvidenceSource.CUSTOMER_STATEMENT:
            meta["evidence_quality"] = "medium"
        else:
            meta["evidence_quality"] = "low"

        if customer_id:
            meta["customer_id"] = str(customer_id)
        if issue_id:
            meta["issue_id"] = str(issue_id)
        if conversation_id:
            meta["conversation_id"] = str(conversation_id)
            meta["source_conversation_id"] = str(conversation_id)
        if source_message_id:
            meta["source_message_id"] = str(source_message_id)
        if recommendation_id:
            meta["recommendation_id"] = str(recommendation_id)
        if issue_category:
            meta["issue_category"] = str(issue_category)
        return meta

    @staticmethod
    def _build_tags(
        *,
        category: MemoryCategory,
        outcome_status: OutcomeStatus,
        evidence_source: EvidenceSource,
        issue_category: str | None = None,
    ) -> list[str]:
        tags = [
            f"category:{category.value}",
            f"outcome:{outcome_status.value}",
            f"source:{evidence_source.value}",
        ]
        if issue_category:
            tags.append(f"issue_category:{issue_category}")
        return tags

    @staticmethod
    def format_ai_suggestion_memory(
        *,
        customer_label: str,
        customer_id: str | None,
        conversation_id: str | None,
        issue_id: str | None,
        issue_category: str,
        customer_message: str,
        recommended_action: str,
        ai_response: str,
        timestamp: str,
    ) -> str:
        return (
            "INTERACTION TYPE: AI GENERATED SUPPORT RESPONSE\n\n"
            f"CUSTOMER: {customer_label}\n"
            f"CUSTOMER ID: {customer_id or 'unknown'}\n"
            f"CONVERSATION ID: {conversation_id or 'standalone'}\n"
            f"ISSUE ID: {issue_id or 'unlinked'}\n"
            f"ISSUE CATEGORY: {issue_category}\n"
            f"TIMESTAMP: {timestamp}\n\n"
            f"CUSTOMER MESSAGE:\n{customer_message.strip()}\n\n"
            f"RECOMMENDED NEXT ACTION:\n{recommended_action.strip()}\n\n"
            f"AI GENERATED RESPONSE:\n{ai_response.strip()}\n\n"
            "STATUS: AI_SUGGESTED (UNCONFIRMED)\n"
            "IMPORTANT CLASSIFICATION:\n"
            "The AI response contains recommendations only.\n"
            "No troubleshooting action has been confirmed as attempted, failed, or successful.\n"
            "Do not classify AI suggestions as customer-confirmed outcomes."
        )

    @staticmethod
    def format_feedback_memory(
        *,
        customer_label: str,
        customer_id: str | None,
        conversation_id: str | None,
        issue_id: str | None,
        recommendation_id: str | None,
        issue: str,
        solution: str,
        outcome_status: OutcomeStatus,
        customer_statement: str | None,
        timestamp: str,
    ) -> str:
        status_labels = {
            OutcomeStatus.SUCCESSFUL: (
                "CUSTOMER CONFIRMED SUCCESS",
                "The customer explicitly confirmed that the solution resolved the issue.",
            ),
            OutcomeStatus.FAILED: (
                "CUSTOMER CONFIRMED FAILURE",
                "The customer explicitly confirmed that the solution did not resolve the issue.",
            ),
            OutcomeStatus.ATTEMPTED: (
                "CUSTOMER CONFIRMED ATTEMPTED",
                "The customer confirmed attempting the solution, but its outcome is not yet known.",
            ),
            OutcomeStatus.NOT_TRIED: (
                "CUSTOMER CONFIRMED NOT TRIED",
                "The customer confirmed they have not tried this recommended solution yet.",
            ),
            OutcomeStatus.NEEDS_MORE_HELP: (
                "CUSTOMER NEEDS MORE HELP",
                "The customer requested additional troubleshooting assistance before confirming resolution.",
            ),
        }
        status_label, explanation = status_labels.get(
            outcome_status,
            ("OUTCOME RECORDED", "Verified customer feedback recorded by RecallDesk."),
        )
        return (
            "MEMORY TYPE: CUSTOMER CONFIRMED FEEDBACK\n\n"
            f"CUSTOMER: {customer_label}\n"
            f"CUSTOMER ID: {customer_id or 'unknown'}\n"
            f"CONVERSATION ID: {conversation_id or 'standalone'}\n"
            f"ISSUE ID: {issue_id or 'unlinked'}\n"
            f"RECOMMENDATION ID: {recommendation_id or 'unlinked'}\n"
            f"TIMESTAMP: {timestamp}\n\n"
            f"ISSUE:\n{issue.strip()}\n\n"
            f"SOLUTION:\n{solution.strip()}\n\n"
            f"OUTCOME:\n{status_label}\n\n"
            f"EXPLANATION:\n{explanation}\n\n"
            f"CUSTOMER STATEMENT:\n{(customer_statement or 'No exact statement provided.').strip()}\n\n"
            "TRUST LEVEL: Explicit customer feedback supplied to RecallDesk.\n"
            "IMPORTANT: This record represents customer-confirmed information. "
            "Do not confuse it with an AI-generated suggestion."
        )

    async def aretain_memory(
        self,
        *,
        bank_id: str | None = None,
        customer_name: str | None = None,
        customer_id: str | None = None,
        content: str,
        category: MemoryCategory,
        outcome_status: OutcomeStatus,
        evidence_source: EvidenceSource,
        issue_id: str | None = None,
        conversation_id: str | None = None,
        source_message_id: str | None = None,
        recommendation_id: str | None = None,
        issue_category: str | None = None,
        verification_status: str | None = None,
        evidence_quality: str | None = None,
        explicitly_stated: bool = False,
        document_id: str | None = None,
        context: str | None = None,
        allow_duplicate: bool = False,
    ) -> dict[str, Any]:
        if not content or not content.strip():
            raise ValueError("Memory content cannot be empty")

        resolved_bank = resolve_bank_id(bank_id=bank_id, customer_name=customer_name)
        timestamp = self._now_iso()
        fingerprint = self._compute_fingerprint(
            bank_id=resolved_bank,
            category=category,
            outcome_status=outcome_status,
            content=content,
            recommendation_id=recommendation_id,
        )
        if not allow_duplicate and self._is_duplicate(fingerprint):
            logger.info(
                "Skipped duplicate memory retention",
                extra={"extra_fields": {"bank_id": resolved_bank, "category": category.value}},
            )
            return {"stored": False, "deduplicated": True, "bank_id": resolved_bank}

        await self._client.aensure_bank(resolved_bank, display_name=customer_name or customer_id)
        metadata = self._build_metadata(
            customer_id=customer_id,
            category=category,
            outcome_status=outcome_status,
            evidence_source=evidence_source,
            timestamp=timestamp,
            issue_id=issue_id,
            conversation_id=conversation_id,
            source_message_id=source_message_id,
            recommendation_id=recommendation_id,
            issue_category=issue_category,
            verification_status=verification_status,
            evidence_quality=evidence_quality,
            explicitly_stated=explicitly_stated,
        )
        tags = self._build_tags(
            category=category,
            outcome_status=outcome_status,
            evidence_source=evidence_source,
            issue_category=issue_category,
        )
        result = await self._client.aretain(
            resolved_bank,
            content=content,
            timestamp=timestamp,
            context=context or f"RecallDesk customer support ({category.value})",
            document_id=document_id,
            metadata=metadata,
            tags=tags,
        )
        self._record_fingerprint(fingerprint, timestamp)
        return {"stored": True, "deduplicated": False, "bank_id": resolved_bank, "result": result}

    def retain_memory_sync(
        self,
        *,
        bank_id: str | None = None,
        customer_name: str | None = None,
        customer_id: str | None = None,
        content: str,
        category: MemoryCategory,
        outcome_status: OutcomeStatus,
        evidence_source: EvidenceSource,
        issue_id: str | None = None,
        conversation_id: str | None = None,
        source_message_id: str | None = None,
        recommendation_id: str | None = None,
        issue_category: str | None = None,
        verification_status: str | None = None,
        evidence_quality: str | None = None,
        explicitly_stated: bool = False,
        document_id: str | None = None,
        context: str | None = None,
        allow_duplicate: bool = False,
    ) -> dict[str, Any]:
        if not content or not content.strip():
            raise ValueError("Memory content cannot be empty")

        resolved_bank = resolve_bank_id(bank_id=bank_id, customer_name=customer_name)
        timestamp = self._now_iso()
        fingerprint = self._compute_fingerprint(
            bank_id=resolved_bank,
            category=category,
            outcome_status=outcome_status,
            content=content,
            recommendation_id=recommendation_id,
        )
        if not allow_duplicate and self._is_duplicate(fingerprint):
            return {"stored": False, "deduplicated": True, "bank_id": resolved_bank}

        self._client.ensure_bank(resolved_bank, display_name=customer_name or customer_id)
        metadata = self._build_metadata(
            customer_id=customer_id,
            category=category,
            outcome_status=outcome_status,
            evidence_source=evidence_source,
            timestamp=timestamp,
            issue_id=issue_id,
            conversation_id=conversation_id,
            source_message_id=source_message_id,
            recommendation_id=recommendation_id,
            issue_category=issue_category,
            verification_status=verification_status,
            evidence_quality=evidence_quality,
            explicitly_stated=explicitly_stated,
        )
        tags = self._build_tags(
            category=category,
            outcome_status=outcome_status,
            evidence_source=evidence_source,
            issue_category=issue_category,
        )
        result = self._client.retain(
            resolved_bank,
            content=content,
            timestamp=timestamp,
            context=context or f"RecallDesk customer support ({category.value})",
            document_id=document_id,
            metadata=metadata,
            tags=tags,
        )
        self._record_fingerprint(fingerprint, timestamp)
        return {"stored": True, "deduplicated": False, "bank_id": resolved_bank, "result": result}
