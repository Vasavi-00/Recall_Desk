"""Typed Pydantic models for the RecallDesk Resolution DNA intelligence engine."""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class AttemptOutcomeState(str, Enum):
    """Granular 8-state lifecycle for troubleshooting attempts."""

    SUGGESTED = "suggested"
    ATTEMPTED = "attempted"
    FAILED = "failed"
    PARTIALLY_SUCCESSFUL = "partially_successful"
    TEMPORARILY_SUCCESSFUL = "temporarily_successful"
    CONFIRMED_SUCCESSFUL = "confirmed_successful"
    UNKNOWN = "unknown"
    SUPERSEDED = "superseded"


class RecurrenceClassification(str, Enum):
    """5-state issue recurrence classification."""

    NEW_ISSUE = "NEW_ISSUE"
    RELATED_ISSUE = "RELATED_ISSUE"
    RECURRING_ISSUE = "RECURRING_ISSUE"
    RESOLVED_ISSUE_RETURNED = "RESOLVED_ISSUE_RETURNED"
    UNRESOLVED_EXISTING_ISSUE = "UNRESOLVED_EXISTING_ISSUE"


class EpistemicStatus(str, Enum):
    """Strict epistemological labeling preventing inferred hypotheses from posing as facts."""

    CONFIRMED_FACT = "confirmed_fact"
    SUPPORTED_PATTERN = "supported_pattern"
    HYPOTHESIS = "hypothesis"
    UNKNOWN = "unknown"


class IssueFingerprint(BaseModel):
    """Normalized structured representation of a reported support incident."""

    fingerprint_id: Optional[str] = None
    issue_id: Optional[str] = None
    conversation_id: Optional[str] = None
    issue_category: str = "general_inquiry"
    primary_issue: str
    product_app: Optional[str] = None
    symptoms: List[str] = Field(default_factory=list)
    error_codes: List[str] = Field(default_factory=list)
    environment: Dict[str, str] = Field(default_factory=dict)
    trigger_condition: Optional[str] = None
    frequency: Literal["single", "intermittent", "recurring", "persistent"] = "single"
    severity: Literal["low", "medium", "high", "critical"] = "medium"
    fingerprint_hash: str
    occurrence_count: int = 1
    first_seen_at: Optional[str] = None
    last_seen_at: Optional[str] = None


class TroubleshootingAttemptRecord(BaseModel):
    """Structured attempt record tied to customer, issue, ticket, and outcome evidence."""

    id: str
    customer_id: str
    issue_id: str
    ticket_id: str
    recommendation_id: Optional[str] = None
    fingerprint_id: Optional[str] = None
    proposed_solution: str
    actual_action_performed: Optional[str] = None
    environment: Dict[str, str] = Field(default_factory=dict)
    expected_outcome: Optional[str] = None
    customer_feedback: Optional[str] = None
    outcome_state: AttemptOutcomeState = AttemptOutcomeState.SUGGESTED
    evidence: List[str] = Field(default_factory=list)
    confidence: float = 0.5
    risk_level: Literal["low", "medium", "high"] = "low"
    requires_confirmation: bool = False
    issue_returned: bool = False
    superseded_by: Optional[str] = None
    created_at: str
    updated_at: str


class RecurrenceMatch(BaseModel):
    """Output from comparing a new issue against prior tickets, issues, and fingerprints."""

    classification: RecurrenceClassification = RecurrenceClassification.NEW_ISSUE
    confidence: float = 0.0
    matched_issue_id: Optional[str] = None
    matched_conversation_id: Optional[str] = None
    matched_issue_title: Optional[str] = None
    matched_issue_status: Optional[str] = None
    matched_fingerprint_hash: Optional[str] = None
    similarity_score: float = 0.0
    occurrence_count: int = 1
    evidence: List[str] = Field(default_factory=list)
    should_reopen_issue: bool = False
    is_returning_issue: bool = False


class PatternInsight(BaseModel):
    """Identified cross-incident failure or relapse pattern with epistemic tagging."""

    pattern_type: str
    epistemic_status: EpistemicStatus = EpistemicStatus.HYPOTHESIS
    summary: str
    evidence: List[str] = Field(default_factory=list)
    occurrence_count: int = 1
    fingerprint_hash: Optional[str] = None


class FailurePatternReport(BaseModel):
    """Structured aggregation of patterns and missing diagnostic info."""

    confirmed_facts: List[PatternInsight] = Field(default_factory=list)
    supported_patterns: List[PatternInsight] = Field(default_factory=list)
    hypotheses: List[PatternInsight] = Field(default_factory=list)
    unknown_diagnostics: List[str] = Field(default_factory=list)
    repeated_failed_solutions: List[str] = Field(default_factory=list)
    temporary_solutions: List[str] = Field(default_factory=list)
    confirmed_successful_solutions: List[str] = Field(default_factory=list)


class ResolutionKnowledgeAction(BaseModel):
    """Candidate diagnostic or remediation action from the Resolution Knowledge Engine."""

    action_id: str
    action: str
    category: str
    target_symptoms: List[str] = Field(default_factory=list)
    action_type: Literal["diagnostic", "remediation", "escalation"] = "remediation"
    diagnostic_value: float = 0.7
    risk_level: Literal["low", "medium", "high"] = "low"
    reversibility: Literal["reversible", "partially_reversible", "irreversible"] = "reversible"
    customer_effort: Literal["low", "medium", "high"] = "low"
    expected_information: str
    requires_confirmation: bool = False
    risk_warning: Optional[str] = None
    default_reason: str = ""


class NextBestActionRecommendation(BaseModel):
    """Calibrated deterministic next-best action decision."""

    recommended_action: str
    reason: str
    supporting_evidence: List[str] = Field(default_factory=list)
    confidence: float
    risk_level: Literal["low", "medium", "high"] = "low"
    reversibility: Literal["reversible", "partially_reversible", "irreversible"] = "reversible"
    expected_information: str
    requires_confirmation: bool = False
    risk_warning: Optional[str] = None
    blocked_actions: List[str] = Field(default_factory=list)
    action_type: Literal["diagnostic", "remediation", "escalation"] = "diagnostic"
    alternative_actions: List[str] = Field(default_factory=list)


class ResolutionDNAAnalysis(BaseModel):
    """Complete turn-level Resolution DNA output consumed by the AI orchestrator & API."""

    customer_id: str
    fingerprint: IssueFingerprint
    recurrence: RecurrenceMatch
    patterns: FailurePatternReport
    next_best_action: NextBestActionRecommendation
    prior_attempts: List[TroubleshootingAttemptRecord] = Field(default_factory=list)
    memory_available: bool = True
    retrieval_latency_ms: float = 0.0

    def to_prompt_context(self) -> str:
        """Format Resolution DNA reasoning context cleanly for LLM prompt injection."""
        fp = self.fingerprint
        rec = self.recurrence
        nba = self.next_best_action
        lines: list[str] = [
            f"FINGERPRINT: primary_issue={fp.primary_issue} | category={fp.issue_category} | "
            f"symptoms={', '.join(fp.symptoms) or 'unspecified'} | "
            f"errors={', '.join(fp.error_codes) or 'none'} | "
            f"trigger={fp.trigger_condition or 'unspecified'} | frequency={fp.frequency} | severity={fp.severity}",
            f"RECURRENCE CLASSIFICATION: {rec.classification.value} "
            f"(confidence={rec.confidence:.2f}, occurrences={rec.occurrence_count})",
        ]
        if rec.evidence:
            lines.append("RECURRENCE EVIDENCE: " + "; ".join(rec.evidence[:4]))
        if self.patterns.repeated_failed_solutions:
            lines.append(
                "CONFIRMED FAILED (DO NOT REPEAT BLINDLY): "
                + "; ".join(self.patterns.repeated_failed_solutions[:5])
            )
        if self.patterns.temporary_solutions:
            lines.append(
                "TEMPORARILY WORKED THEN RETURNED: "
                + "; ".join(self.patterns.temporary_solutions[:4])
            )
        if self.patterns.confirmed_successful_solutions:
            lines.append(
                "PREVIOUSLY WORKED SOLUTIONS: "
                + "; ".join(self.patterns.confirmed_successful_solutions[:4])
            )
        if self.patterns.confirmed_facts:
            lines.append(
                "CONFIRMED FACTS: " + "; ".join(p.summary for p in self.patterns.confirmed_facts[:4])
            )
        if self.patterns.supported_patterns:
            lines.append(
                "SUPPORTED PATTERNS (NOT CONFIRMED ROOT CAUSE): "
                + "; ".join(p.summary for p in self.patterns.supported_patterns[:3])
            )
        if self.patterns.hypotheses:
            lines.append(
                "HYPOTHESES TO TEST (NEVER PRESENT AS CONFIRMED): "
                + "; ".join(p.summary for p in self.patterns.hypotheses[:3])
            )
        lines.append(
            f"CALIBRATED NEXT-BEST ACTION: {nba.recommended_action} "
            f"(risk={nba.risk_level}, requires_confirmation={nba.requires_confirmation}, "
            f"confidence={nba.confidence:.2f}) | Reason: {nba.reason} | Expected info: {nba.expected_information}"
        )
        if nba.risk_warning:
            lines.append(f"SAFETY WARNING: {nba.risk_warning}")
        if self.patterns.unknown_diagnostics:
            lines.append("MISSING DIAGNOSTICS: " + ", ".join(self.patterns.unknown_diagnostics[:3]))
        return "\n".join(lines)


class IssueHistorySummary(BaseModel):
    issue_id: str
    conversation_id: str
    title: str
    category: str
    status: str
    first_reported_at: str
    last_occurrence_at: str
    occurrence_count: int = 1
    fingerprint: Optional[IssueFingerprint] = None


class IssueLinkView(BaseModel):
    id: str
    source_issue_id: str
    target_issue_id: str
    source_title: Optional[str] = None
    target_title: Optional[str] = None
    classification: RecurrenceClassification
    confidence: float
    evidence: List[str] = Field(default_factory=list)
    created_at: str


class ResolutionDNADashboardResponse(BaseModel):
    customer_id: str
    customer_name: str
    bank_id: str
    memory_available: bool = True
    issue_history: List[IssueHistorySummary] = Field(default_factory=list)
    troubleshooting_timeline: List[TroubleshootingAttemptRecord] = Field(default_factory=list)
    patterns: FailurePatternReport = Field(default_factory=FailurePatternReport)
    next_best_action: Optional[NextBestActionRecommendation] = None
    issue_relationships: List[IssueLinkView] = Field(default_factory=list)
    metrics: Dict[str, Any] = Field(default_factory=dict)
