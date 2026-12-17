"""Failure Pattern Analyzer identifying cross-incident evidence with epistemic discipline."""

from __future__ import annotations

from collections import Counter
from typing import List, Optional

from app.memory.models import RetrievedMemoryContext
from app.resolution_dna.models import (
    AttemptOutcomeState,
    EpistemicStatus,
    FailurePatternReport,
    IssueFingerprint,
    PatternInsight,
    RecurrenceClassification,
    RecurrenceMatch,
    TroubleshootingAttemptRecord,
)


def _norm(text: str) -> str:
    return " ".join((text or "").lower().split())


class FailurePatternAnalyzer:
    """Separates verified facts, supported patterns, hypotheses, and missing diagnostics."""

    def analyze(
        self,
        *,
        current_fingerprint: IssueFingerprint,
        recurrence: RecurrenceMatch,
        attempts: List[TroubleshootingAttemptRecord],
        all_fingerprints: List[IssueFingerprint],
        memory_context: RetrievedMemoryContext | None = None,
    ) -> FailurePatternReport:
        confirmed_facts: List[PatternInsight] = []
        supported_patterns: List[PatternInsight] = []
        hypotheses: List[PatternInsight] = []
        unknown_diagnostics: List[str] = []

        failed_solutions: List[str] = []
        temporary_solutions: List[str] = []
        confirmed_successes: List[str] = []

        failure_counts: Counter[str] = Counter()
        seen_fail_norm: set[str] = set()
        seen_temp_norm: set[str] = set()
        seen_succ_norm: set[str] = set()

        # 1. Inspect structured Resolution DNA attempts (source of truth)
        for att in attempts:
            sol = att.proposed_solution.strip()
            sol_norm = _norm(sol)
            if att.outcome_state == AttemptOutcomeState.FAILED:
                failure_counts[sol] += 1
                if sol_norm not in seen_fail_norm:
                    failed_solutions.append(sol)
                    seen_fail_norm.add(sol_norm)
            elif att.outcome_state == AttemptOutcomeState.TEMPORARILY_SUCCESSFUL or (
                att.outcome_state == AttemptOutcomeState.CONFIRMED_SUCCESSFUL and att.issue_returned
            ):
                if sol_norm not in seen_temp_norm:
                    temporary_solutions.append(sol)
                    seen_temp_norm.add(sol_norm)
                confirmed_facts.append(
                    PatternInsight(
                        pattern_type="temporary_improvement",
                        epistemic_status=EpistemicStatus.CONFIRMED_FACT,
                        summary=f"'{sol}' temporarily resolved an earlier occurrence, but the issue returned.",
                        evidence=att.evidence[:3] or [f"Recorded attempt {att.id} relapsed"],
                        occurrence_count=max(2, recurrence.occurrence_count),
                        fingerprint_hash=current_fingerprint.fingerprint_hash,
                    )
                )
            elif att.outcome_state == AttemptOutcomeState.CONFIRMED_SUCCESSFUL:
                if sol_norm not in seen_succ_norm:
                    confirmed_successes.append(sol)
                    seen_succ_norm.add(sol_norm)

        # Merge Hindsight-retrieved verified outcomes (filtered cleanly by customer bank)
        if memory_context and memory_context.available:
            for rec in memory_context.confirmed_failures:
                label = (rec.suggested_solution or rec.text.splitlines()[0]).strip()
                if label and _norm(label) not in seen_fail_norm:
                    failed_solutions.append(label)
                    seen_fail_norm.add(_norm(label))
                    failure_counts[label] += 1
            for rec in memory_context.confirmed_successes:
                label = (rec.suggested_solution or rec.text.splitlines()[0]).strip()
                if not label:
                    continue
                if recurrence.classification == RecurrenceClassification.RESOLVED_ISSUE_RETURNED:
                    if _norm(label) not in seen_temp_norm:
                        temporary_solutions.append(label)
                        seen_temp_norm.add(_norm(label))
                elif _norm(label) not in seen_succ_norm:
                    confirmed_successes.append(label)
                    seen_succ_norm.add(_norm(label))

        # Confirmed failure facts
        for sol in failed_solutions:
            cnt = failure_counts.get(sol, 1)
            confirmed_facts.append(
                PatternInsight(
                    pattern_type="repeated_failure" if cnt >= 2 else "confirmed_failure",
                    epistemic_status=EpistemicStatus.CONFIRMED_FACT,
                    summary=(
                        f"'{sol}' repeatedly failed ({cnt} times) without resolving the problem."
                        if cnt >= 2
                        else f"Customer confirmed '{sol}' failed to resolve the issue."
                    ),
                    evidence=[f"Confirmed failed {cnt} time(s) for customer"],
                    occurrence_count=cnt,
                    fingerprint_hash=current_fingerprint.fingerprint_hash,
                )
            )

        # 2. Repeated symptom / recurrence pattern
        same_cluster_fps = [
            fp
            for fp in all_fingerprints
            if fp.fingerprint_hash == current_fingerprint.fingerprint_hash
            or (set(fp.symptoms) & set(current_fingerprint.symptoms) and fp.issue_category == current_fingerprint.issue_category)
        ]
        occ_total = max(recurrence.occurrence_count, len(same_cluster_fps))
        if occ_total >= 2:
            supported_patterns.append(
                PatternInsight(
                    pattern_type="repeated_symptom",
                    epistemic_status=EpistemicStatus.CONFIRMED_FACT if recurrence.is_returning_issue else EpistemicStatus.SUPPORTED_PATTERN,
                    summary=(
                        f"Recurring '{current_fingerprint.primary_issue.replace('_', ' ')}' "
                        f"observed across {occ_total} occurrence(s)."
                    ),
                    evidence=recurrence.evidence[:4],
                    occurrence_count=occ_total,
                    fingerprint_hash=current_fingerprint.fingerprint_hash,
                )
            )

        # 3. Environment-specific, update regression & network patterns (supported pattern / hypothesis only!)
        env = current_fingerprint.environment or {}
        if current_fingerprint.trigger_condition == "after_update":
            hypotheses.append(
                PatternInsight(
                    pattern_type="update_regression",
                    epistemic_status=EpistemicStatus.HYPOTHESIS,
                    summary=(
                        f"Possible update-induced regression (version={env.get('app_version', 'unspecified')}); "
                        "needs log/version verification."
                    ),
                    evidence=["Customer reported onset after update"],
                    occurrence_count=occ_total,
                    fingerprint_hash=current_fingerprint.fingerprint_hash,
                )
            )
        if env.get("os") and occ_total >= 2:
            supported_patterns.append(
                PatternInsight(
                    pattern_type="environment_specific",
                    epistemic_status=EpistemicStatus.SUPPORTED_PATTERN,
                    summary=f"Occurrences appear linked to {env['os']}" + (f" ({env['browser']})" if env.get("browser") else "") + " environment.",
                    evidence=[f"Recorded environment: {', '.join(f'{k}={v}' for k, v in env.items())}"],
                    occurrence_count=occ_total,
                    fingerprint_hash=current_fingerprint.fingerprint_hash,
                )
            )
        if env.get("network"):
            hypotheses.append(
                PatternInsight(
                    pattern_type="network_condition",
                    epistemic_status=EpistemicStatus.HYPOTHESIS,
                    summary=f"Network condition ({env['network']}) may contribute to this failure; needs verification on direct connection.",
                    evidence=[f"Network attribute detected: {env['network']}"],
                    occurrence_count=1,
                    fingerprint_hash=current_fingerprint.fingerprint_hash,
                )
            )

        # 4. Missing diagnostics identification
        performed_text = " ".join(_norm(a.proposed_solution) for a in attempts)
        if current_fingerprint.issue_category in {"application_crash", "technical_error"} and "log" not in performed_text:
            unknown_diagnostics.append("Application crash/runtime logs have not been collected yet")
        if not env.get("os"):
            unknown_diagnostics.append("Customer operating system not yet verified")
        if not current_fingerprint.error_codes:
            unknown_diagnostics.append("Exact error code or status message not yet captured")
        if current_fingerprint.issue_category == "application_crash" and not env.get("app_version"):
            unknown_diagnostics.append("Installed application version unknown")

        # Deduplicate pattern summaries
        def _dedup_insights(items: List[PatternInsight]) -> List[PatternInsight]:
            out: List[PatternInsight] = []
            seen: set[str] = set()
            for item in items:
                key = f"{item.pattern_type}:{item.summary}"
                if key not in seen:
                    seen.add(key)
                    out.append(item)
            return out

        return FailurePatternReport(
            confirmed_facts=_dedup_insights(confirmed_facts),
            supported_patterns=_dedup_insights(supported_patterns),
            hypotheses=_dedup_insights(hypotheses),
            unknown_diagnostics=unknown_diagnostics[:4],
            repeated_failed_solutions=failed_solutions,
            temporary_solutions=temporary_solutions,
            confirmed_successful_solutions=confirmed_successes,
        )
