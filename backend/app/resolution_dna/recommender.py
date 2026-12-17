"""Next-Best Action Recommender using deterministic, evidence-calibrated scoring."""

from __future__ import annotations

import re
from typing import List

from app.resolution_dna.knowledge import ResolutionKnowledgeEngine
from app.resolution_dna.models import (
    FailurePatternReport,
    IssueFingerprint,
    NextBestActionRecommendation,
    RecurrenceMatch,
    ResolutionKnowledgeAction,
)


def _tokens(text: str) -> set[str]:
    stop = {"the", "a", "an", "and", "or", "to", "for", "of", "with", "in", "on", "your", "app", "application", "issue"}
    return {t for t in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(t) > 2 and t not in stop}


def _overlaps(candidate_action: str, prior_solutions: List[str]) -> str | None:
    cand_tok = _tokens(candidate_action)
    if not cand_tok:
        return None
    for prior in prior_solutions:
        p_tok = _tokens(prior)
        if not p_tok:
            continue
        inter = cand_tok & p_tok
        # Strong semantic keyword overlap checks (e.g. "cache", "reinstall", "password reset", "logs")
        coverage = len(inter) / max(1, min(len(cand_tok), len(p_tok)))
        if (len(inter) >= 2 and coverage >= 0.45) or ("cache" in inter) or ("reinstall" in inter) or ("password" in inter and "reset" in inter):
            return prior
    return None


class NextBestActionRecommender:
    """Scores candidate actions transparently without LLM-invented numeric confidence."""

    def __init__(self, knowledge: ResolutionKnowledgeEngine | None = None):
        self.knowledge = knowledge or ResolutionKnowledgeEngine()

    def recommend(
        self,
        *,
        fingerprint: IssueFingerprint,
        recurrence: RecurrenceMatch,
        patterns: FailurePatternReport,
        allow_high_risk: bool = False,
        requested_action_text: str | None = None,
    ) -> NextBestActionRecommendation:
        candidates = self.knowledge.get_candidates(fingerprint.issue_category)
        failed_list = patterns.repeated_failed_solutions
        temp_list = patterns.temporary_solutions
        success_list = patterns.confirmed_successful_solutions

        # If caller explicitly evaluates a risky/destructive proposed action, flag safeguards directly
        if requested_action_text:
            for cand in candidates:
                if cand.risk_level == "high" and _overlaps(cand.action, [requested_action_text]):
                    return NextBestActionRecommendation(
                        recommended_action=cand.action,
                        reason=cand.default_reason,
                        supporting_evidence=[f"Evaluated requested high-risk action: {cand.action}"],
                        confidence=0.62,
                        risk_level="high",
                        reversibility=cand.reversibility,
                        expected_information=cand.expected_information,
                        requires_confirmation=True,
                        risk_warning=cand.risk_warning,
                        blocked_actions=list(failed_list),
                        action_type=cand.action_type,
                    )

        scored: list[tuple[float, ResolutionKnowledgeAction, List[str]]] = []
        blocked_actions: List[str] = list(failed_list)

        for cand in candidates:
            # Never repeat a confirmed failed solution blindly
            failed_match = _overlaps(cand.action, failed_list)
            if failed_match:
                continue

            # Avoid repeating a temporary-only fix when issue returned unless nothing else exists
            temp_match = _overlaps(cand.action, temp_list)
            if temp_match and recurrence.is_returning_issue:
                continue

            score = 0.0
            reasons: List[str] = []

            # 1. Symptom alignment
            sym_hits = set(cand.target_symptoms) & set(fingerprint.symptoms)
            if sym_hits:
                score += 0.30
                reasons.append(f"Targets reported symptom(s): {', '.join(sorted(sym_hits))}")
            elif not cand.target_symptoms:
                score += 0.12

            # 2. Diagnostic value prioritization (especially after failures or relapses)
            diag_weight = 0.35 if (failed_list or temp_list or recurrence.is_returning_issue) else 0.25
            score += cand.diagnostic_value * diag_weight
            if cand.action_type == "diagnostic" and (failed_list or temp_list):
                score += 0.12
                reasons.append("Prioritizes safe diagnostic evidence after prior troubleshooting did not stick")

            # 3. Verified prior success bonus (only if NOT marked temporary/relapsed)
            succ_match = _overlaps(cand.action, success_list)
            if succ_match and not recurrence.is_returning_issue:
                score += 0.25
                reasons.append(f"Previously confirmed effective: {succ_match}")

            # 4. Safety, reversibility & effort calibration
            if cand.risk_level == "low":
                score += 0.15
            elif cand.risk_level == "medium":
                score += 0.05
            else:
                score -= 0.45 if not allow_high_risk else 0.10

            if cand.reversibility == "reversible":
                score += 0.05
            if cand.customer_effort == "low":
                score += 0.05

            scored.append((score, cand, reasons))

        scored.sort(key=lambda item: item[0], reverse=True)

        # Escalate safely if multiple failures occurred and remaining candidates are only high-risk or generic
        non_high_candidates = [item for item in scored if item[1].risk_level != "high"]
        if len(failed_list) >= 3 and not non_high_candidates:
            evidence = [f"Confirmed failed attempts: {', '.join(failed_list[:4])}"]
            if temp_list:
                evidence.append(f"Temporary-only solution(s): {', '.join(temp_list[:3])}")
            return NextBestActionRecommendation(
                recommended_action="Escalate to senior human support engineer with full Resolution DNA history",
                reason="Multiple non-destructive troubleshooting attempts failed; manual engineering review is safest.",
                supporting_evidence=evidence,
                confidence=0.88,
                risk_level="low",
                reversibility="reversible",
                expected_information="Root-cause escalation ticket with confirmed failure log attached",
                requires_confirmation=False,
                blocked_actions=blocked_actions,
                action_type="escalation",
            )

        chosen_list = non_high_candidates if (non_high_candidates and not allow_high_risk) else scored
        if not chosen_list:
            return NextBestActionRecommendation(
                recommended_action="Escalate ticket to human specialist with current diagnostics",
                reason="All safe automated troubleshooting candidates have already been attempted.",
                supporting_evidence=[f"Failed attempts: {', '.join(failed_list[:4])}"],
                confidence=0.82,
                risk_level="low",
                reversibility="reversible",
                expected_information="Human specialist investigation",
                requires_confirmation=False,
                blocked_actions=blocked_actions,
                action_type="escalation",
            )

        best_score, best_cand, best_reasons = chosen_list[0]
        supporting_evidence: List[str] = []
        for sol in temp_list[:2]:
            supporting_evidence.append(f"Prior temporary solution '{sol}' — issue returned")
        for sol in failed_list[:2]:
            supporting_evidence.append(f"Prior failed solution '{sol}' excluded")
        supporting_evidence.extend(recurrence.evidence[:2])
        supporting_evidence.extend(best_reasons[:2])
        supporting_evidence = list(dict.fromkeys(supporting_evidence))

        # Calibrated confidence formula (strictly deterministic & bounded 0.30..0.95):
        # base 0.42 + symptom/score fit + verified evidence bonus - risk penalty
        evidence_bonus = min(0.20, 0.05 * len(supporting_evidence))
        recurrence_bonus = 0.06 if recurrence.is_returning_issue else 0.0
        risk_penalty = 0.15 if best_cand.risk_level == "high" else 0.0
        calibrated_conf = round(
            max(0.30, min(0.94, 0.42 + (best_score * 0.36) + evidence_bonus + recurrence_bonus - risk_penalty)),
            2,
        )

        # Build concise evidence-based reason
        if temp_list and failed_list:
            reason = (
                f"Previous '{temp_list[0]}' only helped temporarily and '{failed_list[0]}' failed; "
                f"{best_cand.default_reason.lower()}"
            )
        elif temp_list:
            reason = f"Previous '{temp_list[0]}' only helped temporarily before the issue returned."
        elif failed_list:
            reason = f"Avoided confirmed failed step ('{failed_list[0]}'); {best_cand.default_reason}"
        else:
            reason = best_cand.default_reason

        alternatives = [item[1].action for item in chosen_list[1:3]]

        return NextBestActionRecommendation(
            recommended_action=best_cand.action,
            reason=reason,
            supporting_evidence=supporting_evidence or ["Evaluated safe diagnostic order for issue category"],
            confidence=calibrated_conf,
            risk_level=best_cand.risk_level,
            reversibility=best_cand.reversibility,
            expected_information=best_cand.expected_information,
            requires_confirmation=best_cand.requires_confirmation,
            risk_warning=best_cand.risk_warning,
            blocked_actions=blocked_actions,
            action_type=best_cand.action_type,
            alternative_actions=alternatives,
        )
