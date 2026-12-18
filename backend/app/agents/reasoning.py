"""Outcome-aware troubleshooting reasoning and failed-solution prevention."""

from __future__ import annotations

import re
from typing import List

from pydantic import BaseModel, Field

from app.agents.issue_classifier import IssueClassification
from app.memory.models import RetrievedMemoryContext


class TroubleshootingPlan(BaseModel):
    """Structured reasoning state passed to prompt generation and validation."""

    blocked_failed_solutions: List[str] = Field(default_factory=list)
    prior_successful_solutions: List[str] = Field(default_factory=list)
    temporarily_successful_solutions: List[str] = Field(default_factory=list)
    pending_attempts: List[str] = Field(default_factory=list)
    unconfirmed_ai_suggestions: List[str] = Field(default_factory=list)
    unresolved_issues: List[str] = Field(default_factory=list)
    known_preferences: List[str] = Field(default_factory=list)
    known_constraints: List[str] = Field(default_factory=list)
    issue_continuity: str = "new_issue"  # new_issue | continuation | recurring_issue | relapsed_resolved_issue | related_issue
    sentiment: str = "neutral"
    frustration_level: str = "calm"
    frustration_signals: List[str] = Field(default_factory=list)
    technical_level: str = "balanced"
    detail_preference: str = "balanced"
    should_run_reflection: bool = False
    reflection_reason: str | None = None
    escalation_recommended: bool = False
    escalation_reason: str | None = None
    diagnostic_strategy: str | None = None


def _normalize_phrase(text: str) -> str:
    return re.sub(r"[^a-z0-9\s]+", " ", text.lower()).strip()


def _significant_tokens(text: str) -> set[str]:
    stopwords = {
        "the", "a", "an", "to", "for", "and", "or", "your", "my", "try", "tried",
        "check", "issue", "problem", "step", "solution", "with", "into", "in", "on",
    }
    return {tok for tok in _normalize_phrase(text).split() if len(tok) > 2 and tok not in stopwords}


def _dedup_labels(records) -> List[str]:
    labels: List[str] = []
    for rec in records:
        label = rec.suggested_solution or rec.text.splitlines()[0]
        if label and label not in labels:
            labels.append(label)
    return labels


class TroubleshootingReasoner:
    """Analyzes customer memories and current issue to guide safe next-step selection."""

    def build_plan(
        self,
        *,
        classification: IssueClassification,
        memory_context: RetrievedMemoryContext,
        issue_continuity: str = "new_issue",
        force_reflection: bool = False,
    ) -> TroubleshootingPlan:
        blocked = _dedup_labels(memory_context.confirmed_failures)
        for rep_fail in getattr(classification, "reported_failed_attempts", []) or []:
            if rep_fail and rep_fail not in blocked:
                blocked.append(rep_fail)
        successes = _dedup_labels(memory_context.confirmed_successes)
        temp_successes = list(successes) if issue_continuity == "relapsed_resolved_issue" else []
        attempts = _dedup_labels(memory_context.confirmed_attempts)
        ai_suggestions = _dedup_labels(memory_context.ai_suggestions)
        unresolved = _dedup_labels(memory_context.unresolved_issues)
        preferences = _dedup_labels(memory_context.preferences)
        constraints = _dedup_labels(memory_context.constraints)

        from app.agents.issue_classifier import detect_sentiment_and_frustration

        mem_sentiment, mem_frustration, mem_signals = detect_sentiment_and_frustration(
            "", prior_failures_count=len(blocked)
        )
        level_rank = {"calm": 0, "mild": 1, "frustrated": 2, "critical": 3}
        frustration_level = (
            classification.frustration_level
            if level_rank.get(classification.frustration_level, 0) >= level_rank.get(mem_frustration, 0)
            else mem_frustration
        )
        sentiment = classification.sentiment if classification.sentiment != "neutral" else mem_sentiment
        if frustration_level == "critical" and sentiment in {"neutral", "frustrated"}:
            sentiment = "highly_frustrated"
        combined_signals = list(dict.fromkeys([*classification.frustration_signals, *mem_signals]))

        should_reflect = False
        reflection_reason = None
        if force_reflection:
            should_reflect = True
            reflection_reason = "explicit_request"
        elif len(blocked) >= 2:
            should_reflect = True
            reflection_reason = "multiple_confirmed_failures"
        elif (classification.escalation_suggested or frustration_level in {"frustrated", "critical"}) and len(memory_context.items) >= 2:
            should_reflect = True
            reflection_reason = "frustration_or_escalation_with_history"

        escalation_recommended = False
        escalation_reason = None
        if len(blocked) >= 3:
            escalation_recommended = True
            escalation_reason = "Three or more troubleshooting steps have already been confirmed as failed."
        elif frustration_level == "critical" and len(blocked) >= 1:
            escalation_recommended = True
            escalation_reason = "Customer is experiencing critical frustration after a prior failed attempt."
        elif classification.escalation_suggested and len(blocked) >= 2:
            escalation_recommended = True
            escalation_reason = "Customer requested escalation after multiple confirmed failed attempts."

        strategy_notes: List[str] = []
        if temp_successes:
            strategy_notes.append(
                "A prior fix only worked temporarily and the issue relapsed. Do NOT repeat short-term symptom clears; target persistent root causes such as token TTL, locked cache files, or background sync triggers."
            )
        if len(blocked) >= 2:
            strategy_notes.append(
                "Two or more basic fixes are already confirmed failed. Skip surface checks (restarts, basic cache clears, password resets) and jump straight to Layer-2 isolation (Safe Mode, clean browser/network test, or exact log/error code capture)."
            )
        elif len(blocked) == 1:
            strategy_notes.append(
                "Acknowledge the prior failed step in one natural clause and pivot immediately to an independent causal layer."
            )
        if escalation_recommended:
            strategy_notes.append(
                "Give at most one low-friction diagnostic check AND summarize failed steps concisely so a human specialist can take over cleanly."
            )
        if constraints:
            strategy_notes.append(
                f"Strictly respect customer constraints: {'; '.join(constraints[:3])}."
            )
        if classification.technical_level == "beginner":
            strategy_notes.append(
                "Explain any technical cause in simple everyday language first before giving numbered UI steps."
            )
        elif classification.technical_level == "advanced":
            strategy_notes.append(
                "Lead with the precise technical mechanism, flags/commands in fenced code blocks, and exact log verification criteria."
            )

        return TroubleshootingPlan(
            blocked_failed_solutions=blocked,
            prior_successful_solutions=successes,
            temporarily_successful_solutions=temp_successes,
            pending_attempts=attempts,
            unconfirmed_ai_suggestions=ai_suggestions,
            unresolved_issues=unresolved,
            known_preferences=preferences,
            known_constraints=constraints,
            issue_continuity=issue_continuity,
            sentiment=sentiment,
            frustration_level=frustration_level,
            frustration_signals=combined_signals,
            technical_level=classification.technical_level,
            detail_preference=classification.detail_preference,
            should_run_reflection=should_reflect,
            reflection_reason=reflection_reason,
            escalation_recommended=escalation_recommended,
            escalation_reason=escalation_reason,
            diagnostic_strategy=" ".join(strategy_notes) if strategy_notes else None,
        )

    @staticmethod
    def filter_redundant_diagnostics(
        missing_diagnostics: List[str],
        customer_environment: dict[str, str] | None = None,
        known_constraints: List[str] | None = None,
    ) -> List[str]:
        """Smart Clarification Engine: drop questions whose answers already exist in environment or memory."""
        if not missing_diagnostics:
            return []
        env = {k.lower(): str(v).lower() for k, v in (customer_environment or {}).items() if v}
        constraints_text = " ".join(known_constraints or []).lower()
        filtered: List[str] = []
        for item in missing_diagnostics:
            low = item.lower()
            if env.get("os") and any(w in low for w in ("operating system", "what os", "which os", "windows", "macos")):
                continue
            if env.get("browser") and any(w in low for w in ("which browser", "what browser", "browser version", "browser")):
                continue
            if env.get("device") and any(w in low for w in ("which device", "what device", "device")):
                continue
            if env.get("channel") and any(w in low for w in ("app or web", "which app", "platform")):
                continue
            if constraints_text and any(tok in constraints_text for tok in _significant_tokens(low)):
                continue
            filtered.append(item)
        return filtered[:2]

    def repeats_confirmed_failure(
        self,
        *,
        recommended_action: str,
        blocked_failed_solutions: List[str],
    ) -> str | None:
        """
        Check whether a generated recommended_action substantially overlaps with a
        customer-confirmed failed solution. Returns the matched failed solution or None.
        """
        rec_tokens = _significant_tokens(recommended_action)
        if not rec_tokens:
            return None
        for failed in blocked_failed_solutions:
            failed_tokens = _significant_tokens(failed)
            if not failed_tokens:
                continue
            overlap = rec_tokens & failed_tokens
            coverage = len(overlap) / max(1, min(len(rec_tokens), len(failed_tokens)))
            if len(overlap) >= 2 and coverage >= 0.6:
                return failed
        return None

    def repeats_confirmed_failure_in_response(
        self,
        *,
        recommended_action: str,
        customer_message: str,
        blocked_failed_solutions: List[str],
    ) -> str | None:
        """
        Check both recommended_action metadata and imperative/action lines in customer_message
        to ensure confirmed failed solutions are never re-recommended in prose.
        """
        direct = self.repeats_confirmed_failure(
            recommended_action=recommended_action,
            blocked_failed_solutions=blocked_failed_solutions,
        )
        if direct:
            return direct
        if not blocked_failed_solutions or not customer_message:
            return None

        ack_markers = (
            "already tried",
            "already confirmed",
            "you tried",
            "didn't work",
            "did not work",
            "didn't resolve",
            "did not resolve",
            "didn't fix",
            "did not fix",
            "not resolve",
            "not fix",
            "not help",
            "failed",
            "won't ask you to repeat",
            "will not ask you to repeat",
            "avoid repeating",
            "skipping",
            "avoiding",
            "without success",
            "unsuccessful",
        )
        ack_lead_prefixes = (
            "since ",
            "because ",
            "as ",
            "given that ",
            "after ",
            "noted that ",
            "while ",
            "even though ",
        )
        action_cues = (
            "try ",
            "please ",
            "start by ",
            "run ",
            "open ",
            "reset ",
            "clear ",
            "reinstall ",
            "restart ",
            "check ",
            "launch ",
            "test ",
        )
        for segment in re.split(r"(?<=[.!?])\s+|\n+", customer_message):
            line = segment.strip()
            if not line:
                continue
            low = line.lower()
            if any(low.startswith(pref) for pref in ack_lead_prefixes) and ", " in line:
                lead, rest = line.split(", ", 1)
                if any(m in lead.lower() for m in ack_markers):
                    line = rest.strip()
                    low = line.lower()
            if not line or any(m in low for m in ack_markers):
                continue
            is_numbered_or_imperative = bool(re.match(r"^(?:\d+[\.\)]|[-*])\s+", line)) or any(
                cue in low for cue in action_cues
            )
            if not is_numbered_or_imperative:
                continue
            matched = self.repeats_confirmed_failure(
                recommended_action=line,
                blocked_failed_solutions=blocked_failed_solutions,
            )
            if matched:
                return matched
        return None
