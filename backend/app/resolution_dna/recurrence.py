"""Recurrence Detection Engine comparing current issues against customer history."""

from __future__ import annotations

import json
from typing import Any, List

from app.database.connection import DatabaseManager
from app.database.repositories import IssueAndFeedbackRepository, ResolutionDNARepository
from app.resolution_dna.fingerprinter import IssueFingerprinter, compute_fingerprint_similarity
from app.resolution_dna.models import (
    IssueFingerprint,
    RecurrenceClassification,
    RecurrenceMatch,
)


def _row_to_fingerprint(row: dict[str, Any]) -> IssueFingerprint:
    return IssueFingerprint(
        fingerprint_id=row["id"],
        issue_id=row["issue_id"],
        conversation_id=row["conversation_id"],
        issue_category=row["issue_category"],
        primary_issue=row["primary_issue"],
        product_app=row.get("product_app"),
        symptoms=json.loads(row.get("symptoms_json") or "[]"),
        error_codes=json.loads(row.get("error_codes_json") or "[]"),
        environment=json.loads(row.get("environment_json") or "{}"),
        trigger_condition=row.get("trigger_condition"),
        frequency=row.get("frequency") or "single",
        severity=row.get("severity") or "medium",
        fingerprint_hash=row["fingerprint_hash"],
        occurrence_count=int(row.get("occurrence_count") or 1),
        first_seen_at=row.get("first_seen_at"),
        last_seen_at=row.get("last_seen_at"),
    )


class RecurrenceDetector:
    """Detects returning, recurring, related, or ongoing unresolved issues per customer."""

    def __init__(self, db: DatabaseManager, fingerprinter: IssueFingerprinter | None = None):
        self.db = db
        self.dna_repo = ResolutionDNARepository(db)
        self.issue_repo = IssueAndFeedbackRepository(db)
        self.fingerprinter = fingerprinter or IssueFingerprinter()

    def detect_recurrence(
        self,
        *,
        customer_id: str,
        current_fingerprint: IssueFingerprint,
        current_issue_id: str | None = None,
        current_conversation_id: str | None = None,
        has_prior_turns_in_conversation: bool = False,
        is_followup: bool = False,
    ) -> RecurrenceMatch:
        prior_fps = self.dna_repo.list_fingerprints_for_customer(customer_id)
        prior_issues = {i["id"]: i for i in self.issue_repo.list_issues_for_customer(customer_id)}
        prior_attempts = self.dna_repo.list_attempts_for_customer(customer_id)

        # Backfill virtual fingerprints from historical issues that predate Resolution DNA
        known_issue_ids = {fp["issue_id"] for fp in prior_fps}
        candidates: List[tuple[IssueFingerprint, dict[str, Any]]] = []
        for row in prior_fps:
            iss = prior_issues.get(row["issue_id"], {})
            candidates.append((_row_to_fingerprint(row), iss))

        for iss_id, iss in prior_issues.items():
            if iss_id in known_issue_ids:
                continue
            vfp = self.fingerprinter.extract_fingerprint(
                iss.get("title") or "",
                issue_id=iss_id,
                conversation_id=iss.get("conversation_id"),
            )
            candidates.append((vfp, iss))

        # Anchor vague cross-conversation follow-ups (e.g., "It is still happening. What next?")
        # to the customer's most recent unresolved/active prior issue so Resolution DNA stays accurate.
        if (
            is_followup
            and not current_fingerprint.symptoms
            and not current_fingerprint.error_codes
            and current_fingerprint.issue_category == "general_inquiry"
        ):
            filtered_candidates = [
                (fp, iss)
                for fp, iss in candidates
                if not (current_issue_id and fp.issue_id == current_issue_id)
            ]
            unresolved_candidates = [
                (fp, iss)
                for fp, iss in filtered_candidates
                if str(iss.get("status") or "open") != "resolved"
            ]
            anchor_pair = unresolved_candidates[0] if unresolved_candidates else (filtered_candidates[0] if filtered_candidates else None)
            if anchor_pair:
                anchor_fp, _ = anchor_pair
                current_fingerprint.issue_category = anchor_fp.issue_category
                current_fingerprint.primary_issue = anchor_fp.primary_issue
                current_fingerprint.product_app = anchor_fp.product_app
                current_fingerprint.symptoms = list(anchor_fp.symptoms)
                current_fingerprint.error_codes = list(anchor_fp.error_codes)
                current_fingerprint.trigger_condition = anchor_fp.trigger_condition
                current_fingerprint.fingerprint_hash = anchor_fp.fingerprint_hash
                if anchor_fp.environment:
                    merged_env = dict(anchor_fp.environment)
                    merged_env.update(current_fingerprint.environment or {})
                    current_fingerprint.environment = merged_env

        # Check current conversation first for ongoing unresolved issue
        best_match: tuple[float, IssueFingerprint, dict[str, Any], List[str]] | None = None
        for hist_fp, hist_issue in candidates:
            if current_issue_id and hist_fp.issue_id == current_issue_id:
                continue
            sim, ev = compute_fingerprint_similarity(current_fingerprint, hist_fp)
            if best_match is None or sim > best_match[0]:
                best_match = (sim, hist_fp, hist_issue, ev)

        # Check if continuation inside current conversation
        if has_prior_turns_in_conversation and current_conversation_id:
            current_iss = prior_issues.get(current_issue_id or "")
            if current_iss and current_iss.get("status") != "resolved":
                # Also check if an older separate ticket matched strongly
                if best_match and best_match[0] >= 0.58:
                    pass
                else:
                    return RecurrenceMatch(
                        classification=RecurrenceClassification.UNRESOLVED_EXISTING_ISSUE,
                        confidence=0.85,
                        matched_issue_id=current_issue_id,
                        matched_conversation_id=current_conversation_id,
                        matched_issue_title=current_iss.get("title"),
                        matched_issue_status=current_iss.get("status"),
                        similarity_score=1.0,
                        occurrence_count=max(1, current_fingerprint.occurrence_count),
                        evidence=["Ongoing unresolved issue in active support conversation"],
                        should_reopen_issue=False,
                        is_returning_issue=False,
                    )

        if best_match is None or best_match[0] < 0.28:
            return RecurrenceMatch(
                classification=RecurrenceClassification.NEW_ISSUE,
                confidence=0.85,
                occurrence_count=1,
                evidence=["No matching historical fingerprint or symptom overlap found"],
            )

        sim, hist_fp, hist_issue, evidence = best_match
        hist_status = str(hist_issue.get("status") or "open")
        hist_issue_id = hist_fp.issue_id or hist_issue.get("id")

        # Count matching historical occurrences + prior confirmed outcomes on that issue
        matching_count = sum(
            1
            for fp, _ in candidates
            if fp.fingerprint_hash == hist_fp.fingerprint_hash
            or compute_fingerprint_similarity(current_fingerprint, fp)[0] >= 0.58
        )
        prior_issue_attempts = [a for a in prior_attempts if a.get("issue_id") == hist_issue_id]
        had_success = hist_status == "resolved" or any(
            a.get("outcome_state") in {"confirmed_successful", "temporarily_successful"}
            for a in prior_issue_attempts
        )

        # Calibrated evidence-weighted confidence
        signal_bonus = min(0.15, 0.04 * len(evidence))
        calibrated_conf = round(min(0.97, max(0.35, sim * 0.85 + signal_bonus)), 4)

        if sim >= 0.58:
            if had_success:
                ev_list = list(evidence) + [
                    f"Prior ticket '{hist_issue.get('title', hist_issue_id)}' was marked resolved/worked before and has returned"
                ]
                return RecurrenceMatch(
                    classification=RecurrenceClassification.RESOLVED_ISSUE_RETURNED,
                    confidence=calibrated_conf,
                    matched_issue_id=hist_issue_id,
                    matched_conversation_id=hist_fp.conversation_id or hist_issue.get("conversation_id"),
                    matched_issue_title=hist_issue.get("title"),
                    matched_issue_status=hist_status,
                    matched_fingerprint_hash=hist_fp.fingerprint_hash,
                    similarity_score=sim,
                    occurrence_count=max(2, matching_count + 1),
                    evidence=ev_list,
                    should_reopen_issue=(hist_status == "resolved"),
                    is_returning_issue=True,
                )

            if hist_status in {"open", "unresolved", "in_progress", "needs_feedback"}:
                classification = (
                    RecurrenceClassification.RECURRING_ISSUE
                    if (matching_count >= 2 or current_fingerprint.frequency == "recurring")
                    else RecurrenceClassification.UNRESOLVED_EXISTING_ISSUE
                )
            else:
                classification = RecurrenceClassification.RECURRING_ISSUE

            ev_list = list(evidence) + [
                f"Matched prior unresolved ticket '{hist_issue.get('title', hist_issue_id)}' (similarity={sim:.2f})"
            ]
            return RecurrenceMatch(
                classification=classification,
                confidence=calibrated_conf,
                matched_issue_id=hist_issue_id,
                matched_conversation_id=hist_fp.conversation_id or hist_issue.get("conversation_id"),
                matched_issue_title=hist_issue.get("title"),
                matched_issue_status=hist_status,
                matched_fingerprint_hash=hist_fp.fingerprint_hash,
                similarity_score=sim,
                occurrence_count=max(2, matching_count + 1),
                evidence=ev_list,
                should_reopen_issue=False,
                is_returning_issue=True,
            )

        # Partial similarity (0.28 <= sim < 0.58): related context, do not merge!
        return RecurrenceMatch(
            classification=RecurrenceClassification.RELATED_ISSUE,
            confidence=round(min(0.75, sim * 0.9), 4),
            matched_issue_id=hist_issue_id,
            matched_conversation_id=hist_fp.conversation_id or hist_issue.get("conversation_id"),
            matched_issue_title=hist_issue.get("title"),
            matched_issue_status=hist_status,
            matched_fingerprint_hash=hist_fp.fingerprint_hash,
            similarity_score=sim,
            occurrence_count=1,
            evidence=evidence or ["Partial environment/category relation only; kept separate from prior issue"],
            should_reopen_issue=False,
            is_returning_issue=False,
        )
