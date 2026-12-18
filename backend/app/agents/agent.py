"""Modular Groq-powered persistent-memory customer support agent."""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any, AsyncIterator, List, Literal, Optional

from groq import AsyncGroq, Groq
from pydantic import BaseModel, Field

from app.agents.followup_resolver import FollowUpResolution, FollowUpResolver
from app.agents.issue_classifier import IssueCategory, IssueClassifier
from app.agents.orchestrator import IntentToolRouter, ToolRoutingPlan
from app.agents.prompts import SYSTEM_PROMPT, build_user_prompt
from app.agents.reasoning import TroubleshootingPlan, TroubleshootingReasoner
from app.agents.researcher import ResearchBundle, ResourceResearcher
from app.agents.validator import MemoryAndResponseValidator, ValidatedMemoryBundle
from app.core.config import Settings, get_settings
from app.core.exceptions import ConfigurationError, LLMServiceError, LLMTimeoutError, ValidationError
from app.core.logging import get_logger, redact_secrets
from app.memory.memory import HindsightMemoryClient, get_memory_client, resolve_bank_id
from app.memory.models import (
    EvidenceSource,
    MemoryCategory,
    OutcomeStatus,
    ReflectionSummary,
    RetrievedMemoryContext,
)
from app.memory.reflection import MemoryReflectionService
from app.memory.retention import MemoryRetentionService
from app.memory.retrieval import MemoryRetrievalService

logger = get_logger("agent")

_MAX_MESSAGE_LENGTH = 4000
_TRANSIENT_LLM_MARKERS = ("timeout", "timed out", "rate limit", "429", "502", "503", "504", "connection")
_FALLBACK_LLM_MARKERS = (
    "429",
    "rate_limit",
    "rate limit",
    "tokens per day",
    "tpd",
    "rpm",
    "capacity",
    "overloaded",
    "decommissioned",
    "empty completion",
    "empty stream",
)
_META_OPEN_TAG = "<recalldesk_meta>"
_META_CLOSE_TAG = "</recalldesk_meta>"


class TokenUsage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class AgentResponse(BaseModel):
    """Structured output returned by SupportAgent."""

    customer_message: str
    issue_category: str
    is_troubleshooting: bool = True
    relevant_history: str
    recommended_action: str
    reason_for_recommendation: str
    clarification_required: bool = False
    confidence: Literal["high", "medium", "low"] = "medium"
    missing_diagnostics: List[str] = Field(default_factory=list)
    detected_constraints: List[str] = Field(default_factory=list)
    detected_preferences: List[str] = Field(default_factory=list)
    blocked_failed_solutions: List[str] = Field(default_factory=list)
    prior_successful_solutions: List[str] = Field(default_factory=list)
    escalation_recommended: bool = False
    escalation_reason: Optional[str] = None
    memory_available: bool = True
    memory_stored: bool = True
    used_reflection: bool = False
    reflection_summary: Optional[ReflectionSummary] = None
    retrieved_context: Optional[RetrievedMemoryContext] = None
    repeated_failure_warning: Optional[str] = None
    researched_sources: List[dict[str, Any]] = Field(default_factory=list)
    knowledge_sources: List[dict[str, Any]] = Field(default_factory=list)
    suggested_replies: List[str] = Field(default_factory=list)
    issue_continuity: str = "new_issue"
    sentiment: str = "neutral"
    frustration_level: str = "calm"
    frustration_signals: List[str] = Field(default_factory=list)
    customer_environment: dict[str, str] = Field(default_factory=dict)
    returning_issue_detected: bool = False
    detected_commitments: List[str] = Field(default_factory=list)
    resolution_dna_summary: Optional[dict[str, Any]] = None
    execution_diagnostics: Optional[dict[str, Any]] = None
    model: str = ""
    token_usage: TokenUsage = Field(default_factory=TokenUsage)


def _strip_code_fences(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def _str_list(val: Any) -> List[str]:
    if not isinstance(val, list):
        return []
    return [str(v).strip() for v in val if isinstance(v, (str, int, float)) and str(v).strip()][:6]


def _normalize_parsed_payload(parsed: dict[str, Any], fallback_category: str) -> dict[str, Any]:
    valid_categories = {c.value for c in IssueCategory}
    cat = str(parsed.get("issue_category") or fallback_category).strip().lower()
    if cat not in valid_categories:
        cat = fallback_category

    confidence = str(parsed.get("confidence") or "medium").strip().lower()
    if confidence not in {"high", "medium", "low"}:
        confidence = "medium"

    raw_env = parsed.get("detected_environment")
    clean_env: dict[str, str] = {}
    if isinstance(raw_env, dict):
        for k, v in raw_env.items():
            ks = str(k).strip().lower()[:30]
            vs = str(v).strip()[:80]
            if ks and vs and vs.lower() not in {"unknown", "none", "n/a"}:
                clean_env[ks] = vs

    raw_frust = str(parsed.get("frustration_level") or "").strip().lower()
    if raw_frust not in {"calm", "mild", "frustrated", "critical"}:
        raw_frust = ""

    raw_sentiment = str(parsed.get("sentiment") or "").strip().lower()
    if raw_sentiment not in {"happy", "neutral", "confused", "disappointed", "frustrated", "angry", "highly_frustrated"}:
        raw_sentiment = ""

    return {
        "customer_message": str(parsed.get("customer_message", "")).strip(),
        "issue_category": cat,
        "is_troubleshooting": bool(parsed.get("is_troubleshooting", cat != IssueCategory.GENERAL_INQUIRY.value)),
        "frustration_level": raw_frust,
        "sentiment": raw_sentiment,
        "detected_environment": clean_env,
        "relevant_history": str(
            parsed.get("relevant_history") or "No prior verified history relevant to this issue."
        ).strip(),
        "recommended_action": str(
            parsed.get("recommended_action") or "Provide requested diagnostic details."
        ).strip(),
        "reason_for_recommendation": str(
            parsed.get("reason_for_recommendation") or "Based on available customer context."
        ).strip(),
        "clarification_required": bool(parsed.get("clarification_required", False)),
        "confidence": confidence,
        "missing_diagnostics": _str_list(parsed.get("missing_diagnostics")),
        "detected_constraints": _str_list(parsed.get("detected_constraints")),
        "detected_preferences": _str_list(parsed.get("detected_preferences")),
        "detected_commitments": _str_list(parsed.get("detected_commitments")),
        "suggested_replies": _str_list(parsed.get("suggested_replies"))[:6],
    }


def _parse_structured_llm_output(raw_content: str, fallback_category: str) -> dict[str, Any]:
    raw = (raw_content or "").strip()
    if not raw:
        raise LLMServiceError("Groq returned an empty response")

    # Preferred format: native Markdown response followed by <recalldesk_meta>{...}</recalldesk_meta>
    meta_match = re.search(
        r"<recalldesk_meta>\s*(.*?)\s*(?:</recalldesk_meta>|$)",
        raw,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if meta_match:
        body = raw[: meta_match.start()].strip()
        meta_raw = _strip_code_fences(meta_match.group(1))
        meta_obj: dict[str, Any] = {}
        try:
            decoded = json.loads(meta_raw, strict=False)
            if isinstance(decoded, dict):
                meta_obj = decoded
        except json.JSONDecodeError:
            inner_json = re.search(r"\{.*\}", meta_raw, flags=re.DOTALL)
            if inner_json:
                try:
                    decoded = json.loads(inner_json.group(0), strict=False)
                    if isinstance(decoded, dict):
                        meta_obj = decoded
                except json.JSONDecodeError:
                    pass
        if body:
            meta_obj["customer_message"] = body
            return _normalize_parsed_payload(meta_obj, fallback_category)

    cleaned = _strip_code_fences(raw)
    for candidate in [cleaned]:
        try:
            parsed = json.loads(candidate, strict=False)
            if isinstance(parsed, dict) and str(parsed.get("customer_message") or "").strip():
                return _normalize_parsed_payload(parsed, fallback_category)
        except json.JSONDecodeError:
            pass

    match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if match:
        try:
            parsed = json.loads(match.group(0), strict=False)
            if isinstance(parsed, dict) and str(parsed.get("customer_message") or "").strip():
                return _normalize_parsed_payload(parsed, fallback_category)
        except json.JSONDecodeError:
            pass

    plain_text = re.sub(r"<recalldesk_meta>.*$", "", raw, flags=re.DOTALL | re.IGNORECASE).strip()
    if not plain_text:
        raise LLMServiceError("Groq returned an empty response")
    return {
        "customer_message": plain_text,
        "issue_category": fallback_category,
        "is_troubleshooting": fallback_category != IssueCategory.GENERAL_INQUIRY.value,
        "relevant_history": "History reviewed during generation.",
        "recommended_action": plain_text.splitlines()[0][:240],
        "reason_for_recommendation": "Generated as plain-text response.",
        "clarification_required": "?" in plain_text,
        "confidence": "medium",
        "missing_diagnostics": [],
        "detected_constraints": [],
        "detected_preferences": [],
        "detected_commitments": [],
        "suggested_replies": [],
        "frustration_level": "",
        "sentiment": "",
        "detected_environment": {},
    }


def _is_transient_llm_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(marker in msg for marker in _TRANSIENT_LLM_MARKERS)


def _should_fallback_model(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(marker in msg for marker in _FALLBACK_LLM_MARKERS)


_MERMAID_BLOCK_RE = re.compile(r"```mermaid\s*[\s\S]*?```", re.IGNORECASE)
_UNEXECUTED_CLAIM_PATTERNS = [
    (
        re.compile(r"\b(i(?:'ve| have)\s+(?:already\s+)?(?:escalated|transferred)\s+(?:your\s+)?(?:ticket|case|issue)[^.!?\n]*[.!?]?)", re.IGNORECASE),
        "I recommend escalating this case to a human specialist if needed (no automatic escalation has been submitted yet).",
    ),
    (
        re.compile(r"\b(?:your\s+)?ticket\s+(?:#?[A-Za-z0-9_-]+\s+)?(?:is\s+now|has\s+been)\s+(?:marked\s+)?(?:resolved|closed|completed)\b[^.!?\n]*[.!?]?", re.IGNORECASE),
        "Please let me know once you confirm it works so we can mark this issue resolved.",
    ),
    (
        re.compile(r"\b(i(?:'ve| have)\s+(?:processed|issued|sent)\s+(?:your\s+)?refund[^.!?\n]*[.!?]?)", re.IGNORECASE),
        "I cannot execute payment refunds directly from chat without billing team verification.",
    ),
]


def _enforce_grounded_claims(text: str) -> str:
    """Ensure AI chat text never falsely claims unexecuted escalations, ticket closures, or refunds."""
    result = text or ""
    for pattern, safe_replacement in _UNEXECUTED_CLAIM_PATTERNS:
        if pattern.search(result):
            result = pattern.sub(safe_replacement, result)
    return result


def _sanitize_customer_message(text: str, *, wants_diagram: bool = False) -> str:
    cleaned = re.sub(r"</?recalldesk_meta[^>]*>", "", text or "", flags=re.IGNORECASE)
    if not wants_diagram:
        cleaned = _MERMAID_BLOCK_RE.sub("", cleaned)
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    cleaned = _enforce_grounded_claims(cleaned)
    return redact_secrets(cleaned.strip())


class SupportAgent:
    """Orchestrates memory retrieval, optional reflection, reasoning, Groq generation, and retention."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        memory_client: HindsightMemoryClient | None = None,
        retrieval_service: MemoryRetrievalService | None = None,
        retention_service: MemoryRetentionService | None = None,
        reflection_service: MemoryReflectionService | None = None,
        classifier: IssueClassifier | None = None,
        reasoner: TroubleshootingReasoner | None = None,
        researcher: ResourceResearcher | None = None,
        followup_resolver: FollowUpResolver | None = None,
        tool_router: IntentToolRouter | None = None,
        validator: MemoryAndResponseValidator | None = None,
        groq_client: Groq | None = None,
        async_groq_client: AsyncGroq | None = None,
    ):
        self._settings = settings or get_settings()
        self._memory_client = memory_client or get_memory_client()
        self._retrieval = retrieval_service or MemoryRetrievalService(self._memory_client, self._settings)
        self._retention = retention_service or MemoryRetentionService(self._memory_client)
        self._reflection = reflection_service or MemoryReflectionService(self._memory_client)
        self._classifier = classifier or IssueClassifier()
        self._reasoner = reasoner or TroubleshootingReasoner()
        self._researcher = researcher or ResourceResearcher(self._settings)
        self._followup = followup_resolver or FollowUpResolver()
        self._router = tool_router or IntentToolRouter()
        self._validator = validator or MemoryAndResponseValidator()
        self._groq_client = groq_client
        self._async_groq_client = async_groq_client

    def _get_sync_groq(self) -> Groq:
        if self._groq_client is not None:
            return self._groq_client
        if not self._settings.groq_api_key:
            raise ConfigurationError("GROQ_API_KEY is missing in environment configuration")
        self._groq_client = Groq(
            api_key=self._settings.groq_api_key,
            timeout=self._settings.groq_timeout_seconds,
        )
        return self._groq_client

    def _get_async_groq(self) -> AsyncGroq:
        if self._async_groq_client is not None:
            return self._async_groq_client
        if not self._settings.groq_api_key:
            raise ConfigurationError("GROQ_API_KEY is missing in environment configuration")
        self._async_groq_client = AsyncGroq(
            api_key=self._settings.groq_api_key,
            timeout=self._settings.groq_timeout_seconds,
        )
        return self._async_groq_client

    @staticmethod
    def _validate_message(customer_message: str) -> str:
        if not customer_message or not customer_message.strip():
            raise ValidationError("Customer message cannot be empty")
        cleaned = customer_message.strip()
        if len(cleaned) > _MAX_MESSAGE_LENGTH:
            raise ValidationError(f"Customer message exceeds maximum length of {_MAX_MESSAGE_LENGTH} characters")
        return cleaned

    @staticmethod
    def _extract_usage(response: Any) -> TokenUsage:
        usage = getattr(response, "usage", None)
        if not usage:
            return TokenUsage()
        return TokenUsage(
            prompt_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
            completion_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
            total_tokens=int(getattr(usage, "total_tokens", 0) or 0),
        )

    @staticmethod
    def _sum_usage(a: TokenUsage, b: TokenUsage) -> TokenUsage:
        return TokenUsage(
            prompt_tokens=a.prompt_tokens + b.prompt_tokens,
            completion_tokens=a.completion_tokens + b.completion_tokens,
            total_tokens=a.total_tokens + b.total_tokens,
        )

    @staticmethod
    def _build_correction_prompt(repeated_match: str) -> str:
        return (
            f"CORRECTION REQUIRED: Your draft recommended '{repeated_match}', which the customer "
            "already confirmed FAILED. Generate a DIFFERENT, concrete next troubleshooting step or ask a "
            "single targeted diagnostic question. Do NOT repeat any confirmed failed solution anywhere in your prose or metadata. "
            "Write your corrected Markdown response followed by <recalldesk_meta>{...}</recalldesk_meta>."
        )

    def _model_candidates(self) -> list[str]:
        models = [self._settings.groq_model]
        fb = (self._settings.groq_fallback_model or "").strip()
        if fb and fb not in models:
            models.append(fb)
        return models

    @staticmethod
    def _format_knowledge_base_context(
        knowledge_articles: list[dict[str, Any]] | None,
        *,
        use_knowledge_base: bool,
    ) -> str | None:
        if knowledge_articles:
            blocks: list[str] = []
            for idx, art in enumerate(knowledge_articles, start=1):
                steps = art.get("steps") or []
                steps_text = (
                    "\n".join(f"   {i}. {st}" for i, st in enumerate(steps, start=1))
                    if steps
                    else "   (No step list)"
                )
                kw_note = (
                    f" | matched={', '.join(art.get('matched_keywords') or [])}"
                    if art.get("matched_keywords")
                    else ""
                )
                blocks.append(
                    f"{idx}. [KB #{art.get('id')} | category={art.get('category')} | "
                    f"version={art.get('product_version') or 'All'} | score={art.get('match_score', 0)}{kw_note}]\n"
                    f"   Title: {art.get('title')}\n"
                    f"   Summary: {art.get('summary')}\n"
                    f"   Documented Steps:\n{steps_text}"
                )
            return "\n\n".join(blocks)
        if use_knowledge_base and knowledge_articles is not None:
            return "No matching internal Knowledge Base playbooks or FAQs found for this query."
        return None

    @staticmethod
    def _build_prior_context_hint(
        previous_chats_context: str | None,
        classification: Any,
        followup: FollowUpResolution,
    ) -> str | None:
        if not previous_chats_context:
            return None
        if classification.category == IssueCategory.GENERAL_INQUIRY or followup.is_followup or classification.intent in {"followup", "ticket_status", "memory_recall"}:
            return previous_chats_context
        return None

    def _build_messages(
        self,
        *,
        customer_label: str,
        issue_category: str,
        cleaned_message: str,
        memory_context: RetrievedMemoryContext,
        plan: TroubleshootingPlan,
        reflection_summary: ReflectionSummary | None,
        conversation_history_text: str | None,
        previous_chats_context: str | None = None,
        merged_environment: dict[str, str] | None = None,
        returning_issue_detected: bool = False,
        research_bundle: ResearchBundle | None = None,
        resolution_dna_context: str | None = None,
        intent: str = "troubleshooting",
        wants_diagram: bool = False,
        effort_context: str | None = None,
        verified_facts_block: str | None = None,
        followup_context_note: str | None = None,
        system_or_ticket_snapshot: str | None = None,
        knowledge_articles: list[dict[str, Any]] | None = None,
        use_knowledge_base: bool = False,
        detected_language: str = "english",
    ) -> list[dict[str, str]]:
        env_text = (
            ", ".join(f"{k}: {v}" for k, v in merged_environment.items())
            if merged_environment
            else None
        )
        kb_context_text = self._format_knowledge_base_context(
            knowledge_articles,
            use_knowledge_base=use_knowledge_base,
        )
        user_prompt = build_user_prompt(
            customer_label=customer_label,
            issue_category=issue_category,
            customer_message=cleaned_message,
            memory_context_text=memory_context.to_prompt_context(),
            blocked_failed_solutions=plan.blocked_failed_solutions,
            prior_successful_solutions=plan.prior_successful_solutions,
            temporarily_successful_solutions=plan.temporarily_successful_solutions,
            known_constraints=plan.known_constraints,
            escalation_note=plan.escalation_reason,
            reflection_summary_text=(
                reflection_summary.summary_text if reflection_summary and reflection_summary.available else None
            ),
            conversation_history_text=conversation_history_text,
            previous_chats_context=previous_chats_context,
            customer_environment_text=env_text,
            issue_continuity=plan.issue_continuity,
            sentiment=plan.sentiment,
            frustration_level=plan.frustration_level,
            frustration_signals=plan.frustration_signals,
            technical_level=plan.technical_level,
            detail_preference=plan.detail_preference,
            returning_issue_detected=returning_issue_detected,
            researched_resources_text=research_bundle.to_prompt_context() if research_bundle else None,
            resolution_dna_context=resolution_dna_context,
            intent=intent,
            wants_diagram=wants_diagram,
            effort_context=effort_context,
            verified_facts_block=verified_facts_block,
            followup_context_note=followup_context_note,
            system_or_ticket_snapshot=system_or_ticket_snapshot,
            knowledge_base_context=kb_context_text,
            diagnostic_strategy=plan.diagnostic_strategy,
            detected_language=detected_language,
        )
        return [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ]

    @staticmethod
    def _merge_frustration(plan_level: str, parsed_level: str) -> str:
        rank = {"calm": 0, "mild": 1, "frustrated": 2, "critical": 3}
        if rank.get(parsed_level, 0) > rank.get(plan_level, 0):
            return parsed_level
        return plan_level

    @staticmethod
    def _merge_environment(
        stored_env: dict[str, str] | None,
        det_env: dict[str, str] | None,
        llm_env: dict[str, str] | None,
    ) -> dict[str, str]:
        merged: dict[str, str] = {}
        for src in (stored_env or {}, llm_env or {}, det_env or {}):
            for k, v in src.items():
                if v and str(v).strip():
                    merged[str(k)] = str(v).strip()
        return merged

    @staticmethod
    def _apply_resolution_dna_to_plan(plan: TroubleshootingPlan, dna_analysis: Any | None) -> dict[str, Any] | None:
        if dna_analysis is None:
            return None
        for sol in getattr(dna_analysis.patterns, "repeated_failed_solutions", []) or []:
            if sol and sol not in plan.blocked_failed_solutions:
                plan.blocked_failed_solutions.append(sol)
        for sol in getattr(dna_analysis.patterns, "temporary_solutions", []) or []:
            if sol and sol not in plan.temporarily_successful_solutions:
                plan.temporarily_successful_solutions.append(sol)
        for sol in getattr(dna_analysis.patterns, "confirmed_successful_solutions", []) or []:
            if sol and sol not in plan.prior_successful_solutions:
                plan.prior_successful_solutions.append(sol)
        nba = getattr(dna_analysis, "next_best_action", None)
        if nba and getattr(nba, "action_type", "") == "escalation" and not plan.escalation_recommended:
            plan.escalation_recommended = True
            plan.escalation_reason = nba.reason
        return {
            "fingerprint": dna_analysis.fingerprint.model_dump(),
            "recurrence": dna_analysis.recurrence.model_dump(),
            "patterns": dna_analysis.patterns.model_dump(),
            "next_best_action": dna_analysis.next_best_action.model_dump(),
            "retrieval_latency_ms": dna_analysis.retrieval_latency_ms,
        }

    def _build_agent_response(
        self,
        *,
        parsed: dict[str, Any],
        plan: TroubleshootingPlan,
        memory_context: RetrievedMemoryContext,
        used_reflection: bool,
        reflection_summary: ReflectionSummary | None,
        memory_stored: bool,
        repeated_warning: str | None,
        usage: TokenUsage,
        merged_environment: dict[str, str] | None = None,
        returning_issue_detected: bool = False,
        research_bundle: ResearchBundle | None = None,
        knowledge_articles: list[dict[str, Any]] | None = None,
        resolution_dna_summary: dict[str, Any] | None = None,
        execution_diagnostics: dict[str, Any] | None = None,
        used_model: str | None = None,
    ) -> AgentResponse:
        sources = [
            {
                "source": r.source,
                "title": r.title,
                "snippet": r.snippet,
                "url": r.url,
                "resource_type": r.resource_type,
            }
            for r in (research_bundle.resources if research_bundle else [])
        ]
        kb_sources = [
            {
                "id": a.get("id"),
                "title": a.get("title"),
                "category": a.get("category"),
                "product_version": a.get("product_version"),
                "summary": a.get("summary"),
                "match_score": a.get("match_score"),
                "matched_keywords": a.get("matched_keywords") or [],
            }
            for a in (knowledge_articles or [])
        ]
        final_frustration = self._merge_frustration(plan.frustration_level, parsed.get("frustration_level", ""))
        final_sentiment = parsed.get("sentiment") or plan.sentiment
        final_env = self._merge_environment(merged_environment, None, parsed.get("detected_environment"))
        filtered_missing = self._reasoner.filter_redundant_diagnostics(
            parsed["missing_diagnostics"],
            customer_environment=final_env,
            known_constraints=plan.known_constraints,
        )
        return AgentResponse(
            customer_message=redact_secrets(parsed["customer_message"]),
            issue_category=parsed["issue_category"],
            is_troubleshooting=parsed["is_troubleshooting"],
            relevant_history=parsed["relevant_history"],
            recommended_action=parsed["recommended_action"],
            reason_for_recommendation=parsed["reason_for_recommendation"],
            clarification_required=parsed["clarification_required"],
            confidence=parsed["confidence"],
            missing_diagnostics=filtered_missing,
            detected_constraints=parsed["detected_constraints"],
            detected_preferences=parsed["detected_preferences"],
            blocked_failed_solutions=plan.blocked_failed_solutions,
            prior_successful_solutions=plan.prior_successful_solutions,
            escalation_recommended=plan.escalation_recommended or final_frustration == "critical",
            escalation_reason=(
                plan.escalation_reason
                or ("Customer frustration level is critical; proactive human escalation recommended." if final_frustration == "critical" else None)
            ),
            memory_available=memory_context.available,
            memory_stored=memory_stored,
            used_reflection=used_reflection,
            reflection_summary=reflection_summary,
            retrieved_context=memory_context,
            repeated_failure_warning=repeated_warning,
            researched_sources=sources,
            knowledge_sources=kb_sources,
            suggested_replies=parsed["suggested_replies"],
            issue_continuity=plan.issue_continuity,
            sentiment=final_sentiment,
            frustration_level=final_frustration,
            frustration_signals=plan.frustration_signals,
            customer_environment=final_env,
            returning_issue_detected=returning_issue_detected,
            detected_commitments=parsed.get("detected_commitments", []),
            resolution_dna_summary=resolution_dna_summary,
            execution_diagnostics=execution_diagnostics,
            model=used_model or self._settings.groq_model,
            token_usage=usage,
        )

    def _prepare_context_state(
        self,
        *,
        cleaned_message: str,
        resolved_bank: str,
        conversation_history_text: str | None,
        previous_chats_context: str | None,
        prior_failures_count: int = 0,
    ) -> tuple[Any, FollowUpResolution, str, ToolRoutingPlan]:
        classification = self._classifier.classify(cleaned_message, prior_failures_count=prior_failures_count)
        followup = self._followup.resolve(
            cleaned_message,
            conversation_history_text=conversation_history_text,
            previous_chats_context=previous_chats_context,
        )
        effective_intent = classification.intent
        if followup.is_followup and followup.resolved_entity and effective_intent in {"troubleshooting", "followup", "explanation"}:
            # Follow-up about a previously discussed product routes to live product orchestration
            if any(k in (followup.active_topic or followup.resolved_entity).lower() for k in ("iphone", "pixel", "galaxy", "macbook", "ipad", "phone", "laptop")):
                effective_intent = "product_purchase"
        is_tech = classification.category.value in {"authentication", "technical_error", "payment"}
        route_plan = self._router.route(intent=effective_intent, is_technical=is_tech)
        return classification, followup, effective_intent, route_plan

    def _build_execution_diagnostics(
        self,
        *,
        customer_id: str | None,
        resolved_bank: str,
        effective_intent: str,
        route_plan: ToolRoutingPlan,
        memory_context: RetrievedMemoryContext,
        validated_memories: ValidatedMemoryBundle,
        followup: FollowUpResolution,
        research_bundle: ResearchBundle,
        knowledge_articles: list[dict[str, Any]] | None = None,
        usage: TokenUsage,
        used_model: str | None = None,
        regen_count: int,
        validation_issues: List[str],
        memory_stored: bool,
        elapsed_ms: float,
        errors: List[str],
    ) -> dict[str, Any]:
        return {
            "intent_detected": effective_intent,
            "customer_identity_verified": {"customer_id": customer_id, "bank_id": resolved_bank},
            "memory_retrieval_attempted": route_plan.use_memory,
            "relevant_memories_retrieved_count": len(memory_context.items),
            "memory_sources": validated_memories.memory_sources,
            "filtered_cross_customer_count": validated_memories.filtered_cross_customer_count,
            "excluded_outdated_count": validated_memories.excluded_outdated_count,
            "knowledge_retrieval_attempted": bool(route_plan.use_knowledge_base and knowledge_articles is not None),
            "knowledge_articles_retrieved_count": len(knowledge_articles or []),
            "knowledge_sources": [
                {
                    "id": a.get("id"),
                    "title": a.get("title"),
                    "category": a.get("category"),
                    "product_version": a.get("product_version"),
                    "match_score": a.get("match_score"),
                    "matched_keywords": a.get("matched_keywords") or [],
                }
                for a in (knowledge_articles or [])
            ],
            "external_search_executed": bool(research_bundle.external_attempted),
            "search_sources": [
                {
                    "source": r.source,
                    "title": r.title,
                    "url": r.url,
                    "authority": r.authority,
                    "retrieved_at": r.retrieved_at,
                }
                for r in research_bundle.resources
            ],
            "followup_resolved": followup.model_dump() if followup.is_followup else None,
            "context_summary_passed_to_groq": {
                "verified_facts_keys": list(validated_memories.verified_facts.keys()),
                "verified_budget": validated_memories.verified_facts.get("budget"),
                "search_mode": route_plan.search_mode,
                "used_ticket_db": route_plan.use_ticket_db,
                "used_system_health": route_plan.use_system_health,
            },
            "model_response_generated": {
                "model": used_model or self._settings.groq_model,
                "token_usage": usage.model_dump(),
                "corrective_regenerations": regen_count,
                "validation_issues": validation_issues,
            },
            "memory_persistence_completed": memory_stored,
            "total_processing_time_ms": round(elapsed_ms, 2),
            "errors": errors,
        }

    async def _acall_groq_with_retry(self, messages: list[dict[str, str]]) -> tuple[str, TokenUsage, str]:
        client = self._get_async_groq()
        max_attempts = max(1, self._settings.groq_max_retries + 1)
        last_exc: Exception | None = None
        candidates = self._model_candidates()

        for model_idx, model_name in enumerate(candidates):
            has_fallback = model_idx < len(candidates) - 1
            for attempt in range(1, max_attempts + 1):
                try:
                    response = await asyncio.wait_for(
                        client.chat.completions.create(
                            model=model_name,
                            messages=messages,
                            temperature=self._settings.groq_temperature,
                            max_tokens=self._settings.groq_max_tokens,
                        ),
                        timeout=self._settings.groq_timeout_seconds,
                    )
                    content = response.choices[0].message.content if response.choices else None
                    if not content or not content.strip():
                        raise LLMServiceError("Groq returned an empty completion")
                    return content, self._extract_usage(response), model_name
                except asyncio.TimeoutError as exc:
                    last_exc = exc
                    if attempt == max_attempts:
                        raise LLMTimeoutError("The AI model timed out while generating a response") from exc
                except LLMServiceError as exc:
                    last_exc = exc
                    if has_fallback and _should_fallback_model(exc):
                        logger.warning(
                            "Primary Groq model returned empty completion; falling back",
                            extra={"extra_fields": {"failed_model": model_name, "fallback_model": candidates[model_idx + 1]}},
                        )
                        break
                    raise
                except Exception as exc:
                    last_exc = exc
                    if has_fallback and _should_fallback_model(exc):
                        logger.warning(
                            "Primary Groq model hit rate/capacity limit; falling back",
                            extra={"extra_fields": {"failed_model": model_name, "fallback_model": candidates[model_idx + 1], "error": redact_secrets(str(exc))}},
                        )
                        break
                    if not _is_transient_llm_error(exc) or attempt == max_attempts:
                        break
                await asyncio.sleep(min(2.0, 0.5 * (2 ** (attempt - 1))))
            else:
                continue
            if has_fallback and last_exc and _should_fallback_model(last_exc):
                continue
            break

        if isinstance(last_exc, asyncio.TimeoutError) or "timeout" in str(last_exc).lower():
            raise LLMTimeoutError("The AI model timed out while generating a response") from last_exc
        raise LLMServiceError(f"Groq generation failed: {redact_secrets(str(last_exc))}") from last_exc

    def _call_groq_with_retry_sync(self, messages: list[dict[str, str]]) -> tuple[str, TokenUsage, str]:
        client = self._get_sync_groq()
        max_attempts = max(1, self._settings.groq_max_retries + 1)
        last_exc: Exception | None = None
        candidates = self._model_candidates()

        for model_idx, model_name in enumerate(candidates):
            has_fallback = model_idx < len(candidates) - 1
            for attempt in range(1, max_attempts + 1):
                try:
                    response = client.chat.completions.create(
                        model=model_name,
                        messages=messages,
                        temperature=self._settings.groq_temperature,
                        max_tokens=self._settings.groq_max_tokens,
                    )
                    content = response.choices[0].message.content if response.choices else None
                    if not content or not content.strip():
                        raise LLMServiceError("Groq returned an empty completion")
                    return content, self._extract_usage(response), model_name
                except LLMServiceError as exc:
                    last_exc = exc
                    if has_fallback and _should_fallback_model(exc):
                        logger.warning(
                            "Primary Groq model returned empty completion (sync); falling back",
                            extra={"extra_fields": {"failed_model": model_name, "fallback_model": candidates[model_idx + 1]}},
                        )
                        break
                    raise
                except Exception as exc:
                    last_exc = exc
                    if has_fallback and _should_fallback_model(exc):
                        logger.warning(
                            "Primary Groq model hit rate/capacity limit (sync); falling back",
                            extra={"extra_fields": {"failed_model": model_name, "fallback_model": candidates[model_idx + 1], "error": redact_secrets(str(exc))}},
                        )
                        break
                    if not _is_transient_llm_error(exc) or attempt == max_attempts:
                        break
                time.sleep(min(2.0, 0.5 * (2 ** (attempt - 1))))
            else:
                continue
            if has_fallback and last_exc and _should_fallback_model(last_exc):
                continue
            break

        if "timeout" in str(last_exc).lower():
            raise LLMTimeoutError("The AI model timed out while generating a response") from last_exc
        raise LLMServiceError(f"Groq generation failed: {redact_secrets(str(last_exc))}") from last_exc

    def _prepare_retention_items(
        self,
        *,
        customer_label: str,
        customer_id: str | None,
        conversation_id: str | None,
        source_message_id: str | None = None,
        issue_id: str | None,
        cleaned_message: str,
        parsed: dict[str, Any],
        prior_environment: dict[str, str] | None = None,
        explicit_customer_facts: dict[str, str] | None = None,
        reported_failed_attempts: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Build deduplicated, provenance-aware memory payloads for async and sync retention."""
        items: list[dict[str, Any]] = [
            {
                "content": self._retention.format_ai_suggestion_memory(
                    customer_label=customer_label,
                    customer_id=customer_id,
                    conversation_id=conversation_id,
                    issue_id=issue_id,
                    issue_category=parsed["issue_category"],
                    customer_message=cleaned_message,
                    recommended_action=parsed["recommended_action"],
                    ai_response=parsed["customer_message"],
                    timestamp=self._retention._now_iso(),
                ),
                "category": MemoryCategory.TROUBLESHOOTING_SUGGESTION,
                "outcome_status": OutcomeStatus.AI_SUGGESTED,
                "evidence_source": EvidenceSource.AI_AGENT,
                "issue_id": issue_id,
                "conversation_id": conversation_id,
                "source_message_id": source_message_id,
                "issue_category": parsed["issue_category"],
                "verification_status": "ai_suggestion",
                "evidence_quality": "low",
                "explicitly_stated": False,
                "allow_duplicate": True,
            }
        ]
        for fk, fv in (explicit_customer_facts or {}).items():
            if not fv:
                continue
            label = "CUSTOMER BUDGET STATED BY CUSTOMER" if fk == "budget" else f"EXPLICIT PREFERENCE ({fk.upper()}) STATED BY CUSTOMER"
            items.append(
                {
                    "content": f"{label} ({customer_label}): {fk}={fv}",
                    "category": MemoryCategory.CUSTOMER_IDENTITY_PREFERENCE,
                    "outcome_status": OutcomeStatus.UNKNOWN,
                    "evidence_source": EvidenceSource.CUSTOMER_STATEMENT,
                    "conversation_id": conversation_id,
                    "source_message_id": source_message_id,
                    "verification_status": "explicit_customer_fact",
                    "evidence_quality": "high",
                    "explicitly_stated": True,
                }
            )
        for constraint in parsed["detected_constraints"]:
            items.append(
                {
                    "content": f"IMPORTANT CONSTRAINT STATED BY CUSTOMER ({customer_label}): {constraint}",
                    "category": MemoryCategory.IMPORTANT_CONSTRAINT,
                    "outcome_status": OutcomeStatus.UNKNOWN,
                    "evidence_source": EvidenceSource.CUSTOMER_STATEMENT,
                    "conversation_id": conversation_id,
                    "source_message_id": source_message_id,
                    "verification_status": "explicit_customer_fact",
                    "evidence_quality": "high",
                    "explicitly_stated": True,
                }
            )
        for pref in parsed["detected_preferences"]:
            items.append(
                {
                    "content": f"CUSTOMER PREFERENCE STATED BY CUSTOMER ({customer_label}): {pref}",
                    "category": MemoryCategory.CUSTOMER_IDENTITY_PREFERENCE,
                    "outcome_status": OutcomeStatus.UNKNOWN,
                    "evidence_source": EvidenceSource.CUSTOMER_STATEMENT,
                    "conversation_id": conversation_id,
                    "source_message_id": source_message_id,
                    "verification_status": "explicit_customer_fact",
                    "evidence_quality": "medium",
                    "explicitly_stated": True,
                }
            )
        for commitment in parsed.get("detected_commitments", []):
            items.append(
                {
                    "content": f"FOLLOW-UP COMMITMENT ({customer_label}): {commitment}",
                    "category": MemoryCategory.INTERACTION_SUMMARY,
                    "outcome_status": OutcomeStatus.UNKNOWN,
                    "evidence_source": EvidenceSource.AI_AGENT,
                    "conversation_id": conversation_id,
                    "source_message_id": source_message_id,
                    "verification_status": "ai_suggestion",
                    "evidence_quality": "low",
                    "explicitly_stated": False,
                }
            )
        env_map = parsed.get("detected_environment") or {}
        if env_map:
            conflicts = [
                f"{k}: {prior_environment[k]} -> {env_map[k]}"
                for k in env_map
                if prior_environment and k in prior_environment and prior_environment[k].lower() != env_map[k].lower()
            ]
            env_str = ", ".join(f"{k}={v}" for k, v in env_map.items())
            content = f"CUSTOMER ENVIRONMENT ({customer_label}): {env_str}"
            if conflicts:
                content += f" | UPDATED FROM PRIOR RECORD ({'; '.join(conflicts)})"
            items.append(
                {
                    "content": content,
                    "category": MemoryCategory.CUSTOMER_IDENTITY_PREFERENCE,
                    "outcome_status": OutcomeStatus.UNKNOWN,
                    "evidence_source": EvidenceSource.CUSTOMER_STATEMENT,
                    "conversation_id": conversation_id,
                    "source_message_id": source_message_id,
                    "verification_status": "explicit_customer_fact",
                    "evidence_quality": "high",
                    "explicitly_stated": True,
                }
            )
        for failed_step in (reported_failed_attempts or []):
            if not failed_step:
                continue
            items.append(
                {
                    "content": self._retention.format_feedback_memory(
                        customer_label=customer_label,
                        customer_id=customer_id,
                        conversation_id=conversation_id,
                        issue_id=issue_id,
                        recommendation_id=None,
                        issue=cleaned_message[:200],
                        solution=failed_step,
                        outcome_status=OutcomeStatus.FAILED,
                        customer_statement=cleaned_message[:300],
                        timestamp=self._retention._now_iso(),
                    ),
                    "category": MemoryCategory.CONFIRMED_FAILURE,
                    "outcome_status": OutcomeStatus.FAILED,
                    "evidence_source": EvidenceSource.CUSTOMER_STATEMENT,
                    "issue_id": issue_id,
                    "conversation_id": conversation_id,
                    "source_message_id": source_message_id,
                    "issue_category": parsed["issue_category"],
                    "verification_status": "confirmed_feedback",
                    "evidence_quality": "high",
                    "explicitly_stated": True,
                }
            )
        return items

    async def _aretain_interaction(
        self,
        *,
        resolved_bank: str,
        customer_label: str,
        customer_name: str | None,
        customer_id: str | None,
        conversation_id: str | None,
        source_message_id: str | None = None,
        issue_id: str | None,
        cleaned_message: str,
        parsed: dict[str, Any],
        prior_environment: dict[str, str] | None = None,
        explicit_customer_facts: dict[str, str] | None = None,
        reported_failed_attempts: list[str] | None = None,
    ) -> bool:
        try:
            items = self._prepare_retention_items(
                customer_label=customer_label,
                customer_id=customer_id,
                conversation_id=conversation_id,
                source_message_id=source_message_id,
                issue_id=issue_id,
                cleaned_message=cleaned_message,
                parsed=parsed,
                prior_environment=prior_environment,
                explicit_customer_facts=explicit_customer_facts,
                reported_failed_attempts=reported_failed_attempts,
            )
            for item in items:
                await self._retention.aretain_memory(
                    bank_id=resolved_bank,
                    customer_name=customer_name,
                    customer_id=customer_id,
                    **item,
                )
            return True
        except Exception as exc:
            logger.error(
                "Failed to retain AI interaction memory",
                extra={"extra_fields": {"bank_id": resolved_bank, "error": str(exc)}},
            )
            return False

    def _retain_interaction_sync(
        self,
        *,
        resolved_bank: str,
        customer_label: str,
        customer_name: str | None,
        customer_id: str | None,
        conversation_id: str | None,
        source_message_id: str | None = None,
        issue_id: str | None,
        cleaned_message: str,
        parsed: dict[str, Any],
        prior_environment: dict[str, str] | None = None,
        explicit_customer_facts: dict[str, str] | None = None,
        reported_failed_attempts: list[str] | None = None,
    ) -> bool:
        try:
            items = self._prepare_retention_items(
                customer_label=customer_label,
                customer_id=customer_id,
                conversation_id=conversation_id,
                source_message_id=source_message_id,
                issue_id=issue_id,
                cleaned_message=cleaned_message,
                parsed=parsed,
                prior_environment=prior_environment,
                explicit_customer_facts=explicit_customer_facts,
                reported_failed_attempts=reported_failed_attempts,
            )
            for item in items:
                self._retention.retain_memory_sync(
                    bank_id=resolved_bank,
                    customer_name=customer_name,
                    customer_id=customer_id,
                    **item,
                )
            return True
        except Exception as exc:
            logger.error(
                "Failed to retain AI interaction memory (sync)",
                extra={"extra_fields": {"bank_id": resolved_bank, "error": str(exc)}},
            )
            return False

    async def agenerate_stream(
        self,
        *,
        customer_message: str,
        bank_id: str | None = None,
        customer_name: str | None = None,
        customer_id: str | None = None,
        conversation_id: str | None = None,
        user_message_id: str | None = None,
        issue_id: str | None = None,
        conversation_history_text: str | None = None,
        previous_chats_context: str | None = None,
        stored_environment: dict[str, str] | None = None,
        returning_issue_detected: bool = False,
        issue_continuity: str = "new_issue",
        force_reflection: bool = False,
        store_interaction: bool = True,
        resolution_dna_analysis: Any | None = None,
        effort_context: str | None = None,
        truth_records: list[dict[str, Any]] | None = None,
        system_or_ticket_snapshot: str | None = None,
        knowledge_articles: list[dict[str, Any]] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        t0 = time.perf_counter()
        diag_errors: list[str] = []
        cleaned_message = self._validate_message(customer_message)
        resolved_bank = resolve_bank_id(bank_id=bank_id, customer_name=customer_name)
        customer_label = (customer_name or customer_id or "Customer").strip()
        classification, followup, effective_intent, route_plan = self._prepare_context_state(
            cleaned_message=cleaned_message,
            resolved_bank=resolved_bank,
            conversation_history_text=conversation_history_text,
            previous_chats_context=previous_chats_context,
        )
        prior_hint = self._build_prior_context_hint(previous_chats_context, classification, followup)
        bilingual_retrieval_query = cleaned_message
        if classification.detected_language in {"telugu", "tenglish"} and classification.english_search_terms:
            bilingual_retrieval_query = f"{cleaned_message} ({' '.join(classification.english_search_terms)})"

        yield {"type": "status", "stage": "thinking", "message": "Checking verified memory & context..."}

        if route_plan.use_memory and route_plan.use_external_search:
            memory_context, research_bundle = await asyncio.gather(
                self._retrieval.aretrieve_context(
                    bank_id=resolved_bank,
                    customer_name=customer_name,
                    customer_id=customer_id,
                    query=bilingual_retrieval_query,
                    prior_context_hint=prior_hint,
                ),
                self._researcher.aresearch(
                    message=cleaned_message,
                    issue_category=classification.category.value,
                    search_mode=route_plan.search_mode,
                    search_query_override=followup.resolved_search_query,
                ),
            )
        elif route_plan.use_memory:
            memory_context = await self._retrieval.aretrieve_context(
                bank_id=resolved_bank,
                customer_name=customer_name,
                customer_id=customer_id,
                query=bilingual_retrieval_query,
                prior_context_hint=prior_hint,
            )
            research_bundle = ResearchBundle(query="", resources=[], external_attempted=False)
        elif route_plan.use_external_search:
            memory_context = RetrievedMemoryContext(bank_id=resolved_bank, customer_id=customer_id, available=True)
            research_bundle = await self._researcher.aresearch(
                message=cleaned_message,
                issue_category=classification.category.value,
                search_mode=route_plan.search_mode,
                search_query_override=followup.resolved_search_query,
            )
        else:
            memory_context = RetrievedMemoryContext(bank_id=resolved_bank, customer_id=customer_id, available=True)
            research_bundle = ResearchBundle(query="", resources=[], external_attempted=False)

        if not memory_context.available and memory_context.error_message:
            diag_errors.append(f"memory: {memory_context.error_message}")
        if research_bundle.errors:
            diag_errors.extend(research_bundle.errors)

        validated_memories = self._validator.validate_memories(
            memory_context=memory_context,
            truth_records=truth_records,
            customer_id=customer_id,
            explicit_current_facts=classification.explicit_customer_facts,
        )
        if effective_intent == "product_purchase":
            # Keep only customer preferences, constraints, and product-related notes; hide unrelated login/technical tickets
            memory_context = RetrievedMemoryContext(
                bank_id=memory_context.bank_id,
                customer_id=memory_context.customer_id,
                available=memory_context.available,
                error_message=memory_context.error_message,
                items=memory_context.preferences + memory_context.constraints,
                preferences=memory_context.preferences,
                constraints=memory_context.constraints,
            )
        plan = self._reasoner.build_plan(
            classification=classification,
            memory_context=memory_context,
            issue_continuity=issue_continuity,
            force_reflection=force_reflection,
        )
        dna_summary = self._apply_resolution_dna_to_plan(plan, resolution_dna_analysis)
        merged_env = self._merge_environment(stored_environment, classification.detected_environment, None)

        reflection_summary: ReflectionSummary | None = None
        used_reflection = False
        if plan.should_run_reflection and memory_context.available and route_plan.use_memory:
            reflection_summary = await self._reflection.areflect_customer_history(
                bank_id=resolved_bank,
                customer_name=customer_name,
                customer_id=customer_id,
                focus_query=cleaned_message,
            )
            used_reflection = reflection_summary.available

        messages = self._build_messages(
            customer_label=customer_label,
            issue_category=classification.category.value,
            cleaned_message=cleaned_message,
            memory_context=memory_context,
            plan=plan,
            reflection_summary=reflection_summary,
            conversation_history_text=conversation_history_text,
            previous_chats_context=previous_chats_context,
            merged_environment=merged_env,
            returning_issue_detected=returning_issue_detected,
            research_bundle=research_bundle,
            resolution_dna_context=resolution_dna_analysis.to_prompt_context() if resolution_dna_analysis else None,
            intent=effective_intent,
            wants_diagram=classification.wants_diagram,
            effort_context=effort_context,
            verified_facts_block=validated_memories.to_prompt_block(),
            followup_context_note=followup.context_note,
            system_or_ticket_snapshot=system_or_ticket_snapshot,
            knowledge_articles=knowledge_articles,
            use_knowledge_base=route_plan.use_knowledge_base,
            detected_language=classification.detected_language,
        )

        yield {"type": "status", "stage": "streaming", "message": "Writing response..."}

        client = self._get_async_groq()
        raw_parts: list[str] = []
        emitted_len = 0
        meta_started = False
        usage = TokenUsage()
        guard_len = len(_META_OPEN_TAG)
        candidates = self._model_candidates()
        used_model = candidates[0]

        for model_idx, model_name in enumerate(candidates):
            has_fallback = model_idx < len(candidates) - 1
            raw_parts = []
            emitted_len = 0
            meta_started = False
            try:
                stream = await asyncio.wait_for(
                    client.chat.completions.create(
                        model=model_name,
                        messages=messages,
                        temperature=self._settings.groq_temperature,
                        max_tokens=self._settings.groq_max_tokens,
                        stream=True,
                    ),
                    timeout=self._settings.groq_timeout_seconds,
                )
                async for chunk in stream:
                    if getattr(chunk, "usage", None):
                        usage = self._extract_usage(chunk)
                    choices = getattr(chunk, "choices", None) or []
                    delta = getattr(choices[0], "delta", None) if choices else None
                    piece = getattr(delta, "content", None) if delta else None
                    if not piece:
                        continue
                    raw_parts.append(piece)
                    if meta_started:
                        continue
                    full_so_far = "".join(raw_parts)
                    tag_idx = full_so_far.lower().find(_META_OPEN_TAG)
                    if tag_idx != -1:
                        meta_started = True
                        safe_end = tag_idx
                        if safe_end > emitted_len:
                            yield {"type": "delta", "text": redact_secrets(full_so_far[emitted_len:safe_end])}
                            emitted_len = safe_end
                    else:
                        safe_end = max(emitted_len, len(full_so_far) - guard_len)
                        if safe_end > emitted_len:
                            yield {"type": "delta", "text": redact_secrets(full_so_far[emitted_len:safe_end])}
                            emitted_len = safe_end
                if not "".join(raw_parts).strip():
                    raise LLMServiceError("Groq returned an empty stream")
                used_model = model_name
                break
            except asyncio.TimeoutError as exc:
                raise LLMTimeoutError("The AI model timed out while generating a response") from exc
            except Exception as exc:
                if "timeout" in str(exc).lower():
                    raise LLMTimeoutError("The AI model timed out while generating a response") from exc
                if has_fallback and emitted_len == 0 and _should_fallback_model(exc):
                    logger.warning(
                        "Primary Groq streaming model failed before output; falling back",
                        extra={"extra_fields": {"failed_model": model_name, "fallback_model": candidates[model_idx + 1], "error": redact_secrets(str(exc))}},
                    )
                    continue
                if isinstance(exc, LLMServiceError):
                    raise
                raise LLMServiceError(f"Groq streaming failed: {redact_secrets(str(exc))}") from exc

        raw_output = "".join(raw_parts)
        if not raw_output.strip():
            raise LLMServiceError("Groq returned an empty stream")

        if not meta_started:
            tag_idx = raw_output.lower().find(_META_OPEN_TAG)
            final_visible_end = tag_idx if tag_idx != -1 else len(raw_output)
            if final_visible_end > emitted_len:
                yield {"type": "delta", "text": redact_secrets(raw_output[emitted_len:final_visible_end])}

        parsed = _parse_structured_llm_output(raw_output, classification.category.value)
        sanitized_msg = _sanitize_customer_message(
            parsed["customer_message"], wants_diagram=classification.wants_diagram
        )
        if sanitized_msg != parsed["customer_message"]:
            parsed["customer_message"] = sanitized_msg
            yield {"type": "replace", "text": sanitized_msg}

        regen_count = 0
        repeated_match = self._reasoner.repeats_confirmed_failure_in_response(
            recommended_action=parsed["recommended_action"],
            customer_message=parsed["customer_message"],
            blocked_failed_solutions=plan.blocked_failed_solutions,
        )
        val_res = self._validator.validate_response(
            response_text=parsed["customer_message"],
            intent=effective_intent,
            validated_memories=validated_memories,
            current_message=cleaned_message,
            conversation_history_text=conversation_history_text,
            research_bundle=research_bundle,
        )
        parsed["customer_message"] = val_res.cleaned_text
        if repeated_match or val_res.needs_regeneration:
            corr_instr = (
                self._build_correction_prompt(repeated_match)
                if repeated_match
                else f"CORRECTION REQUIRED: {val_res.correction_instruction}"
            )
            correction_messages = messages + [
                {"role": "assistant", "content": raw_output},
                {"role": "user", "content": corr_instr},
            ]
            try:
                retry_output, retry_usage, used_model = await self._acall_groq_with_retry(correction_messages)
                regen_count += 1
                usage = self._sum_usage(usage, retry_usage)
                parsed = _parse_structured_llm_output(retry_output, classification.category.value)
                parsed["customer_message"] = _sanitize_customer_message(
                    parsed["customer_message"], wants_diagram=classification.wants_diagram
                )
                val_after = self._validator.validate_response(
                    response_text=parsed["customer_message"],
                    intent=effective_intent,
                    validated_memories=validated_memories,
                    current_message=cleaned_message,
                    conversation_history_text=conversation_history_text,
                    research_bundle=research_bundle,
                )
                parsed["customer_message"] = val_after.cleaned_text
                val_res = val_after
                yield {"type": "replace", "text": parsed["customer_message"]}
                repeated_match = self._reasoner.repeats_confirmed_failure_in_response(
                    recommended_action=parsed["recommended_action"],
                    customer_message=parsed["customer_message"],
                    blocked_failed_solutions=plan.blocked_failed_solutions,
                )
            except Exception as exc:
                logger.warning(
                    "Corrective regeneration failed during stream",
                    extra={"extra_fields": {"bank_id": resolved_bank, "error": str(exc)}},
                )
                yield {"type": "replace", "text": parsed["customer_message"]}
        elif val_res.issues_detected:
            yield {"type": "replace", "text": parsed["customer_message"]}

        repeated_warning = (
            f"Recommendation overlapped with previously confirmed failed solution: {repeated_match}"
            if repeated_match
            else None
        )

        memory_stored = False
        if store_interaction and effective_intent != "greeting":
            parsed["detected_environment"] = self._merge_environment(
                stored_environment,
                classification.detected_environment,
                parsed.get("detected_environment"),
            )
            memory_stored = await self._aretain_interaction(
                resolved_bank=resolved_bank,
                customer_label=customer_label,
                customer_name=customer_name,
                customer_id=customer_id,
                conversation_id=conversation_id,
                source_message_id=user_message_id,
                issue_id=issue_id,
                cleaned_message=cleaned_message,
                parsed=parsed,
                prior_environment=stored_environment,
                explicit_customer_facts=classification.explicit_customer_facts,
                reported_failed_attempts=classification.reported_failed_attempts,
            )

        exec_diag = self._build_execution_diagnostics(
            customer_id=customer_id,
            resolved_bank=resolved_bank,
            effective_intent=effective_intent,
            route_plan=route_plan,
            memory_context=memory_context,
            validated_memories=validated_memories,
            followup=followup,
            research_bundle=research_bundle,
            knowledge_articles=knowledge_articles,
            usage=usage,
            used_model=used_model,
            regen_count=regen_count,
            validation_issues=val_res.issues_detected,
            memory_stored=memory_stored,
            elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            errors=diag_errors,
        )

        yield {
            "type": "final",
            "agent_response": self._build_agent_response(
                parsed=parsed,
                plan=plan,
                memory_context=memory_context,
                used_reflection=used_reflection,
                reflection_summary=reflection_summary,
                memory_stored=memory_stored,
                repeated_warning=repeated_warning,
                usage=usage,
                used_model=used_model,
                merged_environment=merged_env,
                returning_issue_detected=returning_issue_detected,
                research_bundle=research_bundle,
                knowledge_articles=knowledge_articles,
                resolution_dna_summary=dna_summary,
                execution_diagnostics=exec_diag,
            ),
        }

    async def agenerate_response(
        self,
        *,
        customer_message: str,
        bank_id: str | None = None,
        customer_name: str | None = None,
        customer_id: str | None = None,
        conversation_id: str | None = None,
        user_message_id: str | None = None,
        issue_id: str | None = None,
        conversation_history_text: str | None = None,
        previous_chats_context: str | None = None,
        stored_environment: dict[str, str] | None = None,
        returning_issue_detected: bool = False,
        issue_continuity: str = "new_issue",
        force_reflection: bool = False,
        store_interaction: bool = True,
        resolution_dna_analysis: Any | None = None,
        effort_context: str | None = None,
        truth_records: list[dict[str, Any]] | None = None,
        system_or_ticket_snapshot: str | None = None,
        knowledge_articles: list[dict[str, Any]] | None = None,
    ) -> AgentResponse:
        t0 = time.perf_counter()
        diag_errors: list[str] = []
        cleaned_message = self._validate_message(customer_message)
        resolved_bank = resolve_bank_id(bank_id=bank_id, customer_name=customer_name)
        customer_label = (customer_name or customer_id or "Customer").strip()
        classification, followup, effective_intent, route_plan = self._prepare_context_state(
            cleaned_message=cleaned_message,
            resolved_bank=resolved_bank,
            conversation_history_text=conversation_history_text,
            previous_chats_context=previous_chats_context,
        )
        prior_hint = self._build_prior_context_hint(previous_chats_context, classification, followup)
        bilingual_retrieval_query = cleaned_message
        if classification.detected_language in {"telugu", "tenglish"} and classification.english_search_terms:
            bilingual_retrieval_query = f"{cleaned_message} ({' '.join(classification.english_search_terms)})"

        if route_plan.use_memory and route_plan.use_external_search:
            memory_context, research_bundle = await asyncio.gather(
                self._retrieval.aretrieve_context(
                    bank_id=resolved_bank,
                    customer_name=customer_name,
                    customer_id=customer_id,
                    query=bilingual_retrieval_query,
                    prior_context_hint=prior_hint,
                ),
                self._researcher.aresearch(
                    message=cleaned_message,
                    issue_category=classification.category.value,
                    search_mode=route_plan.search_mode,
                    search_query_override=followup.resolved_search_query,
                ),
            )
        elif route_plan.use_memory:
            memory_context = await self._retrieval.aretrieve_context(
                bank_id=resolved_bank,
                customer_name=customer_name,
                customer_id=customer_id,
                query=bilingual_retrieval_query,
                prior_context_hint=prior_hint,
            )
            research_bundle = ResearchBundle(query="", resources=[], external_attempted=False)
        elif route_plan.use_external_search:
            memory_context = RetrievedMemoryContext(bank_id=resolved_bank, customer_id=customer_id, available=True)
            research_bundle = await self._researcher.aresearch(
                message=cleaned_message,
                issue_category=classification.category.value,
                search_mode=route_plan.search_mode,
                search_query_override=followup.resolved_search_query,
            )
        else:
            memory_context = RetrievedMemoryContext(bank_id=resolved_bank, customer_id=customer_id, available=True)
            research_bundle = ResearchBundle(query="", resources=[], external_attempted=False)

        if not memory_context.available and memory_context.error_message:
            diag_errors.append(f"memory: {memory_context.error_message}")
        if research_bundle.errors:
            diag_errors.extend(research_bundle.errors)

        validated_memories = self._validator.validate_memories(
            memory_context=memory_context,
            truth_records=truth_records,
            customer_id=customer_id,
            explicit_current_facts=classification.explicit_customer_facts,
        )
        if effective_intent == "product_purchase":
            # Keep only customer preferences, constraints, and product-related notes; hide unrelated login/technical tickets
            memory_context = RetrievedMemoryContext(
                bank_id=memory_context.bank_id,
                customer_id=memory_context.customer_id,
                available=memory_context.available,
                error_message=memory_context.error_message,
                items=memory_context.preferences + memory_context.constraints,
                preferences=memory_context.preferences,
                constraints=memory_context.constraints,
            )
        plan = self._reasoner.build_plan(
            classification=classification,
            memory_context=memory_context,
            issue_continuity=issue_continuity,
            force_reflection=force_reflection,
        )
        dna_summary = self._apply_resolution_dna_to_plan(plan, resolution_dna_analysis)
        merged_env = self._merge_environment(stored_environment, classification.detected_environment, None)

        reflection_summary: ReflectionSummary | None = None
        used_reflection = False
        if plan.should_run_reflection and memory_context.available and route_plan.use_memory:
            reflection_summary = await self._reflection.areflect_customer_history(
                bank_id=resolved_bank,
                customer_name=customer_name,
                customer_id=customer_id,
                focus_query=cleaned_message,
            )
            used_reflection = reflection_summary.available

        messages = self._build_messages(
            customer_label=customer_label,
            issue_category=classification.category.value,
            cleaned_message=cleaned_message,
            memory_context=memory_context,
            plan=plan,
            reflection_summary=reflection_summary,
            conversation_history_text=conversation_history_text,
            previous_chats_context=previous_chats_context,
            merged_environment=merged_env,
            returning_issue_detected=returning_issue_detected,
            research_bundle=research_bundle,
            resolution_dna_context=resolution_dna_analysis.to_prompt_context() if resolution_dna_analysis else None,
            intent=effective_intent,
            wants_diagram=classification.wants_diagram,
            effort_context=effort_context,
            verified_facts_block=validated_memories.to_prompt_block(),
            followup_context_note=followup.context_note,
            system_or_ticket_snapshot=system_or_ticket_snapshot,
            knowledge_articles=knowledge_articles,
            use_knowledge_base=route_plan.use_knowledge_base,
            detected_language=classification.detected_language,
        )
        raw_output, usage, used_model = await self._acall_groq_with_retry(messages)
        parsed = _parse_structured_llm_output(raw_output, classification.category.value)
        parsed["customer_message"] = _sanitize_customer_message(
            parsed["customer_message"], wants_diagram=classification.wants_diagram
        )

        regen_count = 0
        repeated_match = self._reasoner.repeats_confirmed_failure_in_response(
            recommended_action=parsed["recommended_action"],
            customer_message=parsed["customer_message"],
            blocked_failed_solutions=plan.blocked_failed_solutions,
        )
        val_res = self._validator.validate_response(
            response_text=parsed["customer_message"],
            intent=effective_intent,
            validated_memories=validated_memories,
            current_message=cleaned_message,
            conversation_history_text=conversation_history_text,
            research_bundle=research_bundle,
        )
        parsed["customer_message"] = val_res.cleaned_text
        if repeated_match or val_res.needs_regeneration:
            corr_instr = (
                self._build_correction_prompt(repeated_match)
                if repeated_match
                else f"CORRECTION REQUIRED: {val_res.correction_instruction}"
            )
            correction_messages = messages + [
                {"role": "assistant", "content": raw_output},
                {"role": "user", "content": corr_instr},
            ]
            try:
                retry_output, retry_usage, used_model = await self._acall_groq_with_retry(correction_messages)
                regen_count += 1
                usage = self._sum_usage(usage, retry_usage)
                parsed = _parse_structured_llm_output(retry_output, classification.category.value)
                parsed["customer_message"] = _sanitize_customer_message(
                    parsed["customer_message"], wants_diagram=classification.wants_diagram
                )
                val_res = self._validator.validate_response(
                    response_text=parsed["customer_message"],
                    intent=effective_intent,
                    validated_memories=validated_memories,
                    current_message=cleaned_message,
                    conversation_history_text=conversation_history_text,
                    research_bundle=research_bundle,
                )
                parsed["customer_message"] = val_res.cleaned_text
                repeated_match = self._reasoner.repeats_confirmed_failure_in_response(
                    recommended_action=parsed["recommended_action"],
                    customer_message=parsed["customer_message"],
                    blocked_failed_solutions=plan.blocked_failed_solutions,
                )
            except Exception as exc:
                logger.warning(
                    "Corrective regeneration failed; keeping validated initial output",
                    extra={"extra_fields": {"bank_id": resolved_bank, "error": str(exc)}},
                )

        repeated_warning = (
            f"Recommendation overlapped with previously confirmed failed solution: {repeated_match}"
            if repeated_match
            else None
        )

        memory_stored = False
        if store_interaction and effective_intent != "greeting":
            parsed["detected_environment"] = self._merge_environment(
                stored_environment,
                classification.detected_environment,
                parsed.get("detected_environment"),
            )
            memory_stored = await self._aretain_interaction(
                resolved_bank=resolved_bank,
                customer_label=customer_label,
                customer_name=customer_name,
                customer_id=customer_id,
                conversation_id=conversation_id,
                source_message_id=user_message_id,
                issue_id=issue_id,
                cleaned_message=cleaned_message,
                parsed=parsed,
                prior_environment=stored_environment,
                explicit_customer_facts=classification.explicit_customer_facts,
                reported_failed_attempts=classification.reported_failed_attempts,
            )

        exec_diag = self._build_execution_diagnostics(
            customer_id=customer_id,
            resolved_bank=resolved_bank,
            effective_intent=effective_intent,
            route_plan=route_plan,
            memory_context=memory_context,
            validated_memories=validated_memories,
            followup=followup,
            research_bundle=research_bundle,
            knowledge_articles=knowledge_articles,
            usage=usage,
            used_model=used_model,
            regen_count=regen_count,
            validation_issues=val_res.issues_detected,
            memory_stored=memory_stored,
            elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            errors=diag_errors,
        )

        return self._build_agent_response(
            parsed=parsed,
            plan=plan,
            memory_context=memory_context,
            used_reflection=used_reflection,
            reflection_summary=reflection_summary,
            memory_stored=memory_stored,
            repeated_warning=repeated_warning,
            usage=usage,
            used_model=used_model,
            merged_environment=merged_env,
            returning_issue_detected=returning_issue_detected,
            research_bundle=research_bundle,
            knowledge_articles=knowledge_articles,
            resolution_dna_summary=dna_summary,
            execution_diagnostics=exec_diag,
        )

    def generate_response_sync(
        self,
        *,
        customer_message: str,
        bank_id: str | None = None,
        customer_name: str | None = None,
        customer_id: str | None = None,
        conversation_id: str | None = None,
        user_message_id: str | None = None,
        issue_id: str | None = None,
        conversation_history_text: str | None = None,
        previous_chats_context: str | None = None,
        stored_environment: dict[str, str] | None = None,
        returning_issue_detected: bool = False,
        issue_continuity: str = "new_issue",
        force_reflection: bool = False,
        store_interaction: bool = True,
        resolution_dna_analysis: Any | None = None,
        effort_context: str | None = None,
        truth_records: list[dict[str, Any]] | None = None,
        system_or_ticket_snapshot: str | None = None,
        knowledge_articles: list[dict[str, Any]] | None = None,
    ) -> AgentResponse:
        t0 = time.perf_counter()
        diag_errors: list[str] = []
        cleaned_message = self._validate_message(customer_message)
        resolved_bank = resolve_bank_id(bank_id=bank_id, customer_name=customer_name)
        customer_label = (customer_name or customer_id or "Customer").strip()
        classification, followup, effective_intent, route_plan = self._prepare_context_state(
            cleaned_message=cleaned_message,
            resolved_bank=resolved_bank,
            conversation_history_text=conversation_history_text,
            previous_chats_context=previous_chats_context,
        )
        prior_hint = self._build_prior_context_hint(previous_chats_context, classification, followup)
        bilingual_retrieval_query = cleaned_message
        if classification.detected_language in {"telugu", "tenglish"} and classification.english_search_terms:
            bilingual_retrieval_query = f"{cleaned_message} ({' '.join(classification.english_search_terms)})"

        if route_plan.use_memory:
            memory_context = self._retrieval.retrieve_context_sync(
                bank_id=resolved_bank,
                customer_name=customer_name,
                customer_id=customer_id,
                query=bilingual_retrieval_query,
                prior_context_hint=prior_hint,
            )
        else:
            memory_context = RetrievedMemoryContext(bank_id=resolved_bank, customer_id=customer_id, available=True)

        if route_plan.use_external_search:
            research_bundle = self._researcher.research_sync(
                message=cleaned_message,
                issue_category=classification.category.value,
                search_mode=route_plan.search_mode,
                search_query_override=followup.resolved_search_query,
            )
        else:
            research_bundle = ResearchBundle(query="", resources=[], external_attempted=False)

        if not memory_context.available and memory_context.error_message:
            diag_errors.append(f"memory: {memory_context.error_message}")
        if research_bundle.errors:
            diag_errors.extend(research_bundle.errors)

        validated_memories = self._validator.validate_memories(
            memory_context=memory_context,
            truth_records=truth_records,
            customer_id=customer_id,
            explicit_current_facts=classification.explicit_customer_facts,
        )
        if effective_intent == "product_purchase":
            # Keep only customer preferences, constraints, and product-related notes; hide unrelated login/technical tickets
            memory_context = RetrievedMemoryContext(
                bank_id=memory_context.bank_id,
                customer_id=memory_context.customer_id,
                available=memory_context.available,
                error_message=memory_context.error_message,
                items=memory_context.preferences + memory_context.constraints,
                preferences=memory_context.preferences,
                constraints=memory_context.constraints,
            )
        plan = self._reasoner.build_plan(
            classification=classification,
            memory_context=memory_context,
            issue_continuity=issue_continuity,
            force_reflection=force_reflection,
        )
        merged_env = self._merge_environment(stored_environment, classification.detected_environment, None)
        dna_summary = self._apply_resolution_dna_to_plan(plan, resolution_dna_analysis)
        reflection_summary: ReflectionSummary | None = None
        used_reflection = False
        if plan.should_run_reflection and memory_context.available and route_plan.use_memory:
            reflection_summary = self._reflection.reflect_customer_history_sync(
                bank_id=resolved_bank,
                customer_name=customer_name,
                customer_id=customer_id,
                focus_query=cleaned_message,
            )
            used_reflection = reflection_summary.available

        messages = self._build_messages(
            customer_label=customer_label,
            issue_category=classification.category.value,
            cleaned_message=cleaned_message,
            memory_context=memory_context,
            plan=plan,
            reflection_summary=reflection_summary,
            conversation_history_text=conversation_history_text,
            previous_chats_context=previous_chats_context,
            merged_environment=merged_env,
            returning_issue_detected=returning_issue_detected,
            research_bundle=research_bundle,
            resolution_dna_context=resolution_dna_analysis.to_prompt_context() if resolution_dna_analysis else None,
            intent=effective_intent,
            wants_diagram=classification.wants_diagram,
            effort_context=effort_context,
            verified_facts_block=validated_memories.to_prompt_block(),
            followup_context_note=followup.context_note,
            system_or_ticket_snapshot=system_or_ticket_snapshot,
            knowledge_articles=knowledge_articles,
            use_knowledge_base=route_plan.use_knowledge_base,
            detected_language=classification.detected_language,
        )
        raw_output, usage, used_model = self._call_groq_with_retry_sync(messages)
        parsed = _parse_structured_llm_output(raw_output, classification.category.value)
        parsed["customer_message"] = _sanitize_customer_message(
            parsed["customer_message"], wants_diagram=classification.wants_diagram
        )

        regen_count = 0
        repeated_match = self._reasoner.repeats_confirmed_failure_in_response(
            recommended_action=parsed["recommended_action"],
            customer_message=parsed["customer_message"],
            blocked_failed_solutions=plan.blocked_failed_solutions,
        )
        val_res = self._validator.validate_response(
            response_text=parsed["customer_message"],
            intent=effective_intent,
            validated_memories=validated_memories,
            current_message=cleaned_message,
            conversation_history_text=conversation_history_text,
            research_bundle=research_bundle,
        )
        parsed["customer_message"] = val_res.cleaned_text
        if repeated_match or val_res.needs_regeneration:
            corr_instr = (
                self._build_correction_prompt(repeated_match)
                if repeated_match
                else f"CORRECTION REQUIRED: {val_res.correction_instruction}"
            )
            correction_messages = messages + [
                {"role": "assistant", "content": raw_output},
                {"role": "user", "content": corr_instr},
            ]
            try:
                retry_output, retry_usage, used_model = self._call_groq_with_retry_sync(correction_messages)
                regen_count += 1
                usage = self._sum_usage(usage, retry_usage)
                parsed = _parse_structured_llm_output(retry_output, classification.category.value)
                parsed["customer_message"] = _sanitize_customer_message(
                    parsed["customer_message"], wants_diagram=classification.wants_diagram
                )
                val_res = self._validator.validate_response(
                    response_text=parsed["customer_message"],
                    intent=effective_intent,
                    validated_memories=validated_memories,
                    current_message=cleaned_message,
                    conversation_history_text=conversation_history_text,
                    research_bundle=research_bundle,
                )
                parsed["customer_message"] = val_res.cleaned_text
                repeated_match = self._reasoner.repeats_confirmed_failure_in_response(
                    recommended_action=parsed["recommended_action"],
                    customer_message=parsed["customer_message"],
                    blocked_failed_solutions=plan.blocked_failed_solutions,
                )
            except Exception as exc:
                logger.warning(
                    "Corrective regeneration failed (sync); keeping initial output",
                    extra={"extra_fields": {"bank_id": resolved_bank, "error": str(exc)}},
                )

        repeated_warning = (
            f"Recommendation overlapped with previously confirmed failed solution: {repeated_match}"
            if repeated_match
            else None
        )

        memory_stored = False
        if store_interaction and effective_intent != "greeting":
            parsed["detected_environment"] = self._merge_environment(
                stored_environment,
                classification.detected_environment,
                parsed.get("detected_environment"),
            )
            memory_stored = self._retain_interaction_sync(
                resolved_bank=resolved_bank,
                customer_label=customer_label,
                customer_name=customer_name,
                customer_id=customer_id,
                conversation_id=conversation_id,
                source_message_id=user_message_id,
                issue_id=issue_id,
                cleaned_message=cleaned_message,
                parsed=parsed,
                prior_environment=stored_environment,
                explicit_customer_facts=classification.explicit_customer_facts,
                reported_failed_attempts=classification.reported_failed_attempts,
            )

        exec_diag = self._build_execution_diagnostics(
            customer_id=customer_id,
            resolved_bank=resolved_bank,
            effective_intent=effective_intent,
            route_plan=route_plan,
            memory_context=memory_context,
            validated_memories=validated_memories,
            followup=followup,
            research_bundle=research_bundle,
            knowledge_articles=knowledge_articles,
            usage=usage,
            used_model=used_model,
            regen_count=regen_count,
            validation_issues=val_res.issues_detected,
            memory_stored=memory_stored,
            elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            errors=diag_errors,
        )

        return self._build_agent_response(
            parsed=parsed,
            plan=plan,
            memory_context=memory_context,
            used_reflection=used_reflection,
            reflection_summary=reflection_summary,
            memory_stored=memory_stored,
            repeated_warning=repeated_warning,
            usage=usage,
            used_model=used_model,
            merged_environment=merged_env,
            returning_issue_detected=returning_issue_detected,
            research_bundle=research_bundle,
            knowledge_articles=knowledge_articles,
            resolution_dna_summary=dna_summary,
            execution_diagnostics=exec_diag,
        )
