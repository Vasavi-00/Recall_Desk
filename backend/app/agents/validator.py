"""Memory provenance filtering and post-generation response hallucination validation."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.agents.researcher import ResearchBundle
from app.memory.models import MemoryCategory, MemoryItemRecord, RetrievedMemoryContext

_REFERENCING_BUDGET_RE = re.compile(
    r"(?:based\s+on\s+(?:the\s+|your\s+)?budget(?:\s+you\s+mentioned)?|"
    r"(?:with|for|under|within)\s+your\s+(?:stated\s+|mentioned\s+)?budget|"
    r"budget\s+you\s+(?:mentioned|stated|shared|provided)|"
    r"your\s+(?:₹|rs\.?|inr|\$)\s*[\d,]+\s*budget|"
    r"budget\s*\((?:₹|rs\.?|inr|\$)\s*[\d,]+\))",
    re.IGNORECASE,
)

_CURRENCY_AMOUNT_RE = re.compile(r"(?:₹|rs\.?|inr|\$)\s*([\d,]+(?:\s*(?:k|lakh|lac))?)", re.IGNORECASE)
_URL_RE = re.compile(r"https?://[^\s\)\]>\"']+", re.IGNORECASE)


def _norm_amount(raw: str) -> str:
    return re.sub(r"[^0-9a-z]", "", (raw or "").lower())


class ValidatedMemoryBundle(BaseModel):
    verified_facts: Dict[str, str] = Field(default_factory=dict)
    inferred_notes: List[str] = Field(default_factory=list)
    filtered_cross_customer_count: int = 0
    excluded_outdated_count: int = 0
    memory_sources: List[Dict[str, Any]] = Field(default_factory=list)

    def to_prompt_block(self) -> str:
        lines: list[str] = []
        if self.verified_facts:
            lines.append("EXPLICITLY VERIFIED CUSTOMER FACTS (SAFE TO USE):")
            for k, v in self.verified_facts.items():
                lines.append(f"- {k}: {v} [verification=explicit_customer_fact]")
        else:
            lines.append("EXPLICITLY VERIFIED CUSTOMER FACTS: None recorded (do NOT invent budget or preferences).")
        if self.inferred_notes:
            lines.append("UNVERIFIED / INFERRED NOTES (DO NOT PRESENT AS CONFIRMED FACTS):")
            for note in self.inferred_notes[:4]:
                lines.append(f"- {note}")
        return "\n".join(lines)


class ResponseValidationResult(BaseModel):
    cleaned_text: str
    needs_regeneration: bool = False
    correction_instruction: Optional[str] = None
    issues_detected: List[str] = Field(default_factory=list)


class MemoryAndResponseValidator:
    """Enforces strict provenance before prompting and catches hallucinations before responding."""

    def validate_memories(
        self,
        *,
        memory_context: RetrievedMemoryContext,
        truth_records: List[Dict[str, Any]] | None = None,
        customer_id: Optional[str] = None,
        explicit_current_facts: Dict[str, str] | None = None,
    ) -> ValidatedMemoryBundle:
        filtered_cross = 0
        excluded_outdated = 0
        verified: Dict[str, str] = {}
        inferred: List[str] = []
        sources: List[Dict[str, Any]] = []

        # 1) Authoritative structured facts from MemoryTruthEngine (active, newest first, non-outdated/contradicted)
        for tr in truth_records or []:
            if customer_id and tr.get("customer_id") and str(tr["customer_id"]) != str(customer_id):
                filtered_cross += 1
                continue
            status = str(tr.get("truth_status") or "")
            if status in {"outdated", "contradicted"}:
                excluded_outdated += 1
                continue
            subj = str(tr.get("subject_key") or "")
            text = str(tr.get("fact_text") or "")
            val = text.split(":", 1)[-1].strip() if ":" in text else text
            key = subj.replace("preference.", "").replace("environment.", "")
            if key and val and key not in verified:
                verified[key] = val
                sources.append(
                    {
                        "source_type": "truth_record",
                        "record_id": tr.get("id"),
                        "subject_key": subj,
                        "verification_status": status,
                        "timestamp": tr.get("updated_at"),
                    }
                )

        # 2) Check Hindsight memory records for ownership, verification, and preference facts
        safe_items: List[MemoryItemRecord] = []
        for rec in memory_context.items:
            if customer_id and rec.customer_id and str(rec.customer_id) != str(customer_id):
                filtered_cross += 1
                continue
            safe_items.append(rec)
            sources.append(
                {
                    "source_type": "hindsight",
                    "memory_id": rec.memory_id,
                    "category": rec.category.value,
                    "verification_status": rec.verification_status,
                    "evidence_quality": rec.evidence_quality,
                    "source_conversation_id": rec.source_conversation_id,
                    "source_message_id": rec.source_message_id,
                    "timestamp": rec.timestamp,
                }
            )
            if rec.category == MemoryCategory.CUSTOMER_IDENTITY_PREFERENCE and not rec.explicitly_stated:
                if rec.verification_status in {"inferred", "unverified"}:
                    inferred.append(rec.text[:160])

        memory_context.items = safe_items

        # 3) Explicit facts stated in the current user turn always take highest precedence
        for k, v in (explicit_current_facts or {}).items():
            if v:
                verified[k] = v

        return ValidatedMemoryBundle(
            verified_facts=verified,
            inferred_notes=inferred,
            filtered_cross_customer_count=filtered_cross,
            excluded_outdated_count=excluded_outdated,
            memory_sources=sources[:12],
        )

    def validate_response(
        self,
        *,
        response_text: str,
        intent: str,
        validated_memories: ValidatedMemoryBundle,
        current_message: str,
        conversation_history_text: str | None = None,
        research_bundle: ResearchBundle | None = None,
    ) -> ResponseValidationResult:
        text = response_text or ""
        issues: List[str] = []
        needs_regen = False
        correction_parts: List[str] = []

        # Collect all customer-verified budget figures
        verified_budget = validated_memories.verified_facts.get("budget")
        # Also allow amounts the customer themselves wrote in current_message or recent CUSTOMER turns
        customer_lines = [current_message]
        if conversation_history_text:
            for line in conversation_history_text.splitlines():
                if line.startswith("CUSTOMER:"):
                    customer_lines.append(line)
        customer_uttered_text = "\n".join(customer_lines)
        allowed_budget_norms = {_norm_amount(m.group(1)) for m in _CURRENCY_AMOUNT_RE.finditer(customer_uttered_text)}
        if verified_budget:
            for m in _CURRENCY_AMOUNT_RE.finditer(verified_budget):
                allowed_budget_norms.add(_norm_amount(m.group(1)))

        # 1) Check invented budget or false attribution ("budget you mentioned (₹50,000)")
        if _REFERENCING_BUDGET_RE.search(text) and not verified_budget and not allowed_budget_norms:
            issues.append("invented_customer_budget")
            needs_regen = True
            correction_parts.append(
                "Remove any claim about a customer-mentioned budget (the customer has NOT shared a budget). "
                "Ask the customer their preferred budget if helpful instead of inventing one."
            )
            text = _REFERENCING_BUDGET_RE.sub("if you'd like to share your preferred budget", text)
        elif verified_budget:
            # Check if the draft cites a DIFFERENT stale budget number before OR after the word 'budget'
            v_norm = _norm_amount(verified_budget)
            budget_num_patterns = (
                r"budget[^\n.!?]{0,40}?(?:₹|rs\.?|inr|\$)\s*([\d,]+(?:\s*(?:k|lakh|lac))?)",
                r"(?:₹|rs\.?|inr|\$)\s*([\d,]+(?:\s*(?:k|lakh|lac))?)\s*(?:budget|range)",
            )
            for b_pat in budget_num_patterns:
                for m in re.finditer(b_pat, text, re.IGNORECASE):
                    cited_norm = _norm_amount(m.group(1))
                    if cited_norm and v_norm and cited_norm != v_norm:
                        issues.append(f"stale_or_wrong_budget_cited:{m.group(1)}_expected_{verified_budget}")
                        needs_regen = True
                        correction_parts.append(
                            f"Use ONLY the customer's latest verified budget ({verified_budget}), NOT {m.group(1)}."
                        )

        # 2) Product response URL & live pricing integrity
        if intent == "product_purchase":
            retrieved_urls = {
                (res.url or "").rstrip("/").lower()
                for res in (research_bundle.resources if research_bundle else [])
                if res.url
            }
            found_urls = _URL_RE.findall(text)
            unverified_urls: list[str] = []
            for raw_url in found_urls:
                clean_u = raw_url.rstrip(".,;:!?").rstrip("/").lower()
                if clean_u not in retrieved_urls:
                    unverified_urls.append(raw_url.rstrip(".,;:!?"))
            if unverified_urls:
                issues.append("unverified_product_urls_removed")
                needs_regen = True
                correction_parts.append(
                    "Remove ALL URLs that were not explicitly returned in <researched_resources>. "
                    "Use ONLY the exact retrieved URLs or tell the customer which official site to visit by name."
                )
                for bad_u in unverified_urls:
                    text = re.sub(r"<?" + re.escape(bad_u) + r">?", "(check official store website)", text)

            # Ensure ANY price cited in customer_message for product queries comes either from live research or customer budget
            observed_price_norms = set()
            for res in (research_bundle.resources if research_bundle else []):
                for p in getattr(res, "observed_prices", []) or []:
                    for pm in _CURRENCY_AMOUNT_RE.finditer(p):
                        observed_price_norms.add(_norm_amount(pm.group(1)))

            unverified_prices = []
            for pm in _CURRENCY_AMOUNT_RE.finditer(text):
                p_norm = _norm_amount(pm.group(1))
                if not p_norm:
                    continue
                if p_norm not in observed_price_norms and p_norm not in allowed_budget_norms:
                    unverified_prices.append(pm.group(0))

            if unverified_prices:
                issues.append("unverified_product_price_detected")
                needs_regen = True
                correction_parts.append(
                    f"Remove unverified price figure(s) ({', '.join(unverified_prices[:3])}) that did not appear in <researched_resources>. "
                    "Write 'Check current price on the official store/retailer link' instead of estimating prices from training memory."
                )

            # Ensure unverified live pricing is never presented as confirmed real-time India pricing
            has_live_resources = bool(research_bundle and research_bundle.resources)
            if not has_live_resources:
                # Look for concrete price claims for unverified/offline queries
                if unverified_prices or re.search(r"(?:current\s+(?:india\s+)?price|costs?\s+around|priced\s+at)\s*:?\s*(?:₹|rs\.?|inr)", text, re.IGNORECASE):
                    issues.append("unverified_live_price_disclaimer_added")
                    if "could not retrieve live" not in text.lower() and "could not verify" not in text.lower():
                        text += (
                            "\n\n*Note: Live pricing and stock could not be verified from real-time retail sources "
                            "during this check—please verify on the official manufacturer store before purchasing.*"
                        )

        # 3) Redundant environment question check (never re-ask OS/browser/device already verified)
        if intent in {"troubleshooting", "followup", "dissatisfaction"} and validated_memories.verified_facts:
            vf = {k.lower(): str(v) for k, v in validated_memories.verified_facts.items() if v}
            redundant_env_checks = [
                ("os", re.compile(r"\b(?:which|what)\s+(?:operating\s+system|os)\b|\bare\s+you\s+on\s+windows\s+or\s+mac\b", re.IGNORECASE)),
                ("browser", re.compile(r"\b(?:which|what)\s+browser(?:\s+are\s+you\s+using)?\b", re.IGNORECASE)),
                ("device", re.compile(r"\b(?:which|what)\s+device(?:\s+are\s+you\s+using)?\b", re.IGNORECASE)),
                ("channel", re.compile(r"\b(?:desktop\s+app\s+or\s+web|web\s+or\s+mobile\s+app|which\s+platform)\b", re.IGNORECASE)),
            ]
            for env_key, pat in redundant_env_checks:
                if vf.get(env_key) and pat.search(text):
                    issues.append(f"redundant_environment_question:{env_key}")
                    needs_regen = True
                    correction_parts.append(
                        f"The customer's {env_key} is already verified as '{vf[env_key]}'. "
                        f"Do NOT ask which {env_key} they are using; reference '{vf[env_key]}' directly instead."
                    )

        # 4) Clean stray Unicode em dashes outside fenced code blocks for clean natural prose
        if "\u2014" in text:
            parts = text.split("```")
            for idx in range(0, len(parts), 2):
                parts[idx] = re.sub(r"\s*\u2014\s*", ", ", parts[idx])
            text = "```".join(parts)

        return ResponseValidationResult(
            cleaned_text=text.strip(),
            needs_regeneration=needs_regen,
            correction_instruction=" ".join(correction_parts) if correction_parts else None,
            issues_detected=issues,
        )
