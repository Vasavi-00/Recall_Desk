"""Typed memory models, categories, and evidence confidence states."""

from __future__ import annotations

from enum import Enum
from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class MemoryCategory(str, Enum):
    """Supported semantic memory categories stored in Hindsight."""

    CUSTOMER_IDENTITY_PREFERENCE = "customer_identity_preference"
    CUSTOMER_ISSUE = "customer_issue"
    PREVIOUS_CONVERSATION = "previous_conversation"
    TROUBLESHOOTING_SUGGESTION = "troubleshooting_suggestion"
    CONFIRMED_ATTEMPT = "confirmed_attempt"
    CONFIRMED_FAILURE = "confirmed_failure"
    CONFIRMED_SUCCESS = "confirmed_success"
    UNRESOLVED_PROBLEM = "unresolved_problem"
    IMPORTANT_CONSTRAINT = "important_constraint"
    INTERACTION_SUMMARY = "interaction_summary"


class OutcomeStatus(str, Enum):
    """Strict distinction between AI recommendations and verified customer outcomes."""

    AI_SUGGESTED = "ai_suggested"
    NOT_TRIED = "not_tried"
    ATTEMPTED = "attempted"
    FAILED = "failed"
    PARTIALLY_SUCCESSFUL = "partially_successful"
    TEMPORARILY_SUCCESSFUL = "temporarily_successful"
    SUCCESSFUL = "successful"
    NEEDS_MORE_HELP = "needs_more_help"
    UNKNOWN = "unknown"


class EvidenceSource(str, Enum):
    """Origin of a memory record."""

    AI_AGENT = "ai_agent"
    CUSTOMER_FEEDBACK = "customer_feedback"
    CUSTOMER_STATEMENT = "customer_statement"
    SYSTEM_AUDIT = "system_audit"
    LEGACY_MEMORY = "legacy_memory"


class MemoryItemRecord(BaseModel):
    """Normalized memory entry returned from Hindsight retrieval with strict provenance."""

    memory_id: str = ""
    text: str
    category: MemoryCategory = MemoryCategory.PREVIOUS_CONVERSATION
    outcome_status: OutcomeStatus = OutcomeStatus.UNKNOWN
    evidence_source: EvidenceSource = EvidenceSource.LEGACY_MEMORY
    is_customer_confirmed: bool = False
    explicitly_stated: bool = False
    verification_status: str = "unverified"  # explicit_customer_fact | confirmed_feedback | ai_suggestion | inferred | unverified
    evidence_quality: str = "low"  # high | medium | low
    customer_id: Optional[str] = None
    issue_id: Optional[str] = None
    conversation_id: Optional[str] = None
    source_conversation_id: Optional[str] = None
    source_message_id: Optional[str] = None
    recommendation_id: Optional[str] = None
    suggested_solution: Optional[str] = None
    customer_statement: Optional[str] = None
    timestamp: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    metadata: Dict[str, str] = Field(default_factory=dict)
    score: Optional[float] = None


class RetrievedMemoryContext(BaseModel):
    """Structured retrieval result separated by evidence confidence."""

    bank_id: str
    customer_id: Optional[str] = None
    available: bool = True
    error_message: Optional[str] = None
    items: List[MemoryItemRecord] = Field(default_factory=list)
    confirmed_failures: List[MemoryItemRecord] = Field(default_factory=list)
    confirmed_successes: List[MemoryItemRecord] = Field(default_factory=list)
    confirmed_attempts: List[MemoryItemRecord] = Field(default_factory=list)
    ai_suggestions: List[MemoryItemRecord] = Field(default_factory=list)
    unresolved_issues: List[MemoryItemRecord] = Field(default_factory=list)
    preferences: List[MemoryItemRecord] = Field(default_factory=list)
    constraints: List[MemoryItemRecord] = Field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return len(self.items) == 0

    def to_prompt_context(self) -> str:
        """Render separated, evidence-labeled context for LLM reasoning."""
        if not self.available:
            return (
                "MEMORY SERVICE STATUS: Temporarily unavailable. "
                "Do NOT pretend to know the customer's prior history; ask clarifying questions if needed."
            )
        if self.is_empty:
            return "No previous memories found for this customer."

        sections: List[str] = []

        def _format_group(title: str, records: List[MemoryItemRecord]) -> None:
            if not records:
                return
            lines = [f"{title}:"]
            for rec in records[:8]:
                summary = rec.suggested_solution or rec.text
                extra = [f"verification={rec.verification_status}", f"evidence={rec.evidence_quality}"]
                if rec.customer_statement:
                    extra.append(f"customer_statement={rec.customer_statement!r}")
                if rec.source_conversation_id:
                    extra.append(f"conv={rec.source_conversation_id}")
                if rec.timestamp:
                    extra.append(f"at={rec.timestamp}")
                suffix = f" ({', '.join(extra)})"
                lines.append(f"- [{rec.outcome_status.value}] {summary}{suffix}")
            sections.append("\n".join(lines))

        _format_group("CUSTOMER-CONFIRMED FAILED SOLUTIONS (DO NOT REPEAT)", self.confirmed_failures)
        _format_group("CUSTOMER-CONFIRMED SUCCESSFUL SOLUTIONS", self.confirmed_successes)
        _format_group("CUSTOMER-CONFIRMED ATTEMPTED (OUTCOME PENDING)", self.confirmed_attempts)
        _format_group("UNRESOLVED ISSUES", self.unresolved_issues)
        _format_group("CUSTOMER PREFERENCES & CONSTRAINTS", self.preferences + self.constraints)
        _format_group("PREVIOUS AI SUGGESTIONS (NOT CONFIRMED AS ATTEMPTED)", self.ai_suggestions)

        categorized_ids = {
            id(r)
            for group in (
                self.confirmed_failures,
                self.confirmed_successes,
                self.confirmed_attempts,
                self.unresolved_issues,
                self.preferences,
                self.constraints,
                self.ai_suggestions,
            )
            for r in group
        }
        other_items = [r for r in self.items if id(r) not in categorized_ids]
        _format_group("OTHER RELEVANT HISTORY", other_items)

        return "\n\n".join(sections) if sections else "No readable memories found."


class ReflectionSummary(BaseModel):
    """Synthesized customer history generated via Hindsight reflect."""

    bank_id: str
    customer_id: Optional[str] = None
    available: bool = True
    summary_text: str = ""
    recurring_problems: List[str] = Field(default_factory=list)
    attempted_solutions: List[str] = Field(default_factory=list)
    confirmed_failures: List[str] = Field(default_factory=list)
    confirmed_successes: List[str] = Field(default_factory=list)
    unresolved_issues: List[str] = Field(default_factory=list)
    customer_preferences: List[str] = Field(default_factory=list)
    patterns: List[str] = Field(default_factory=list)
    missing_information: List[str] = Field(default_factory=list)
    evidence_count: int = 0
    error_message: Optional[str] = None
