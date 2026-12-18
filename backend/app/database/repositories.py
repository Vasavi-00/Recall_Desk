"""Data access repositories encapsulating parameterized SQL operations."""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from app.core.logging import request_id_var
from app.database.connection import DatabaseManager, utcnow_iso


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


class UserRepository:
    def __init__(self, db: DatabaseManager):
        self.db = db

    def get_by_email(self, email: str) -> dict[str, Any] | None:
        return self.db.fetch_one("SELECT * FROM users WHERE lower(email) = lower(?)", (email.strip(),))

    def get_by_id(self, user_id: str) -> dict[str, Any] | None:
        return self.db.fetch_one("SELECT * FROM users WHERE id = ?", (user_id,))

    def create_user(
        self,
        *,
        user_id: str,
        email: str,
        password_hash: str,
        full_name: str,
        role: str = "customer",
    ) -> dict[str, Any]:
        now = utcnow_iso()
        self.db.execute(
            """
            INSERT INTO users (id, email, password_hash, full_name, role, is_active, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 1, ?, ?)
            """,
            (user_id, email.strip().lower(), password_hash, full_name.strip(), role, now, now),
        )
        return self.get_by_id(user_id)  # type: ignore[return-value]


    def update_user_password(self, user_id: str, password_hash: str) -> None:
        self.db.execute(
            "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
            (password_hash, utcnow_iso(), user_id),
        )

    def update_user_name(self, user_id: str, full_name: str) -> None:
        self.db.execute(
            "UPDATE users SET full_name = ?, updated_at = ? WHERE id = ?",
            (full_name.strip(), utcnow_iso(), user_id),
        )


class CustomerRepository:
    def __init__(self, db: DatabaseManager):
        self.db = db

    def get_by_user_id(self, user_id: str) -> dict[str, Any] | None:
        return self.db.fetch_one("SELECT * FROM customer_profiles WHERE user_id = ?", (user_id,))

    def get_by_id(self, customer_id: str) -> dict[str, Any] | None:
        return self.db.fetch_one("SELECT * FROM customer_profiles WHERE id = ?", (customer_id,))

    def get_by_bank_id(self, bank_id: str) -> dict[str, Any] | None:
        return self.db.fetch_one("SELECT * FROM customer_profiles WHERE bank_id = ?", (bank_id,))

    def list_customers(
        self,
        *,
        search: str | None = None,
        status: str = "active",
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        clauses: list[str] = []
        params: list[Any] = []
        if status == "active":
            clauses.append("COALESCE(cp.is_archived, 0) = 0")
        elif status == "archived":
            clauses.append("COALESCE(cp.is_archived, 0) = 1")
        if search and search.strip():
            like = f"%{search.strip()}%"
            clauses.append("(cp.full_name LIKE ? OR cp.email LIKE ? OR cp.bank_id LIKE ?)")
            params.extend([like, like, like])
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        total_row = self.db.fetch_one(f"SELECT COUNT(*) AS total FROM customer_profiles cp {where}", tuple(params))
        total = int((total_row or {}).get("total", 0))
        rows = self.db.fetch_all(
            f"""
            SELECT
                cp.*,
                (SELECT COUNT(*) FROM conversations c WHERE c.customer_id = cp.id) AS conversation_count,
                (SELECT COUNT(*) FROM issues i WHERE i.customer_id = cp.id) AS issue_count,
                (SELECT COUNT(*) FROM issues i WHERE i.customer_id = cp.id AND i.status != 'resolved') AS unresolved_count,
                (SELECT MAX(c.updated_at) FROM conversations c WHERE c.customer_id = cp.id) AS last_interaction_at
            FROM customer_profiles cp
            {where}
            ORDER BY COALESCE(last_interaction_at, cp.updated_at) DESC
            LIMIT ? OFFSET ?
            """,
            tuple(params + [limit, offset]),
        )
        return rows, total

    def update_profile(
        self,
        *,
        customer_id: str,
        full_name: str | None = None,
        tier: str | None = None,
        preferences: dict[str, Any] | None = None,
        constraints: list[str] | None = None,
    ) -> dict[str, Any] | None:
        now = utcnow_iso()
        current = self.get_by_id(customer_id)
        if current is None:
            return None
        new_name = full_name.strip() if full_name and full_name.strip() else current["full_name"]
        new_tier = tier.strip() if tier and tier.strip() else current["tier"]
        new_prefs = json.dumps(preferences) if preferences is not None else current["preferences_json"]
        new_constraints = json.dumps(constraints) if constraints is not None else current["constraints_json"]
        self.db.execute(
            """
            UPDATE customer_profiles
            SET full_name = ?, tier = ?, preferences_json = ?, constraints_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (new_name, new_tier, new_prefs, new_constraints, now, customer_id),
        )
        if full_name and full_name.strip():
            self.db.execute("UPDATE users SET full_name = ?, updated_at = ? WHERE id = ?", (new_name, now, current["user_id"]))
        return self.get_by_id(customer_id)

    def set_archived(self, customer_id: str, archived: bool) -> dict[str, Any] | None:
        self.db.execute(
            "UPDATE customer_profiles SET is_archived = ?, updated_at = ? WHERE id = ?",
            (1 if archived else 0, utcnow_iso(), customer_id),
        )
        return self.get_by_id(customer_id)

    def create_profile(
        self,
        *,
        customer_id: str,
        user_id: str,
        full_name: str,
        email: str,
        bank_id: str,
        tier: str = "standard",
        preferences: dict[str, Any] | None = None,
        constraints: list[str] | None = None,
    ) -> dict[str, Any]:
        now = utcnow_iso()
        self.db.execute(
            """
            INSERT INTO customer_profiles
                (id, user_id, full_name, email, bank_id, tier, preferences_json, constraints_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                customer_id,
                user_id,
                full_name.strip(),
                email.strip().lower(),
                bank_id,
                tier,
                json.dumps(preferences or {}),
                json.dumps(constraints or []),
                now,
                now,
            ),
        )
        return self.get_by_id(customer_id)  # type: ignore[return-value]

    def update_preferences(
        self,
        *,
        customer_id: str,
        preferences: dict[str, Any],
        constraints: list[str] | None = None,
    ) -> dict[str, Any] | None:
        now = utcnow_iso()
        if constraints is not None:
            self.db.execute(
                "UPDATE customer_profiles SET preferences_json = ?, constraints_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(preferences), json.dumps(constraints), now, customer_id),
            )
        else:
            self.db.execute(
                "UPDATE customer_profiles SET preferences_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(preferences), now, customer_id),
            )
        return self.get_by_id(customer_id)

    def delete_customer_history(self, customer_id: str) -> dict[str, int]:
        """Delete operational support history for a customer while preserving account identity."""
        counts = {
            "conversations": (self.db.fetch_one("SELECT COUNT(*) AS c FROM conversations WHERE customer_id = ?", (customer_id,)) or {}).get("c", 0),
            "issues": (self.db.fetch_one("SELECT COUNT(*) AS c FROM issues WHERE customer_id = ?", (customer_id,)) or {}).get("c", 0),
            "messages": (self.db.fetch_one("SELECT COUNT(*) AS c FROM messages WHERE customer_id = ?", (customer_id,)) or {}).get("c", 0),
        }
        self.db.execute("DELETE FROM conversations WHERE customer_id = ?", (customer_id,))
        self.db.execute(
            "UPDATE customer_profiles SET preferences_json = '{}', constraints_json = '[]', updated_at = ? WHERE id = ?",
            (utcnow_iso(), customer_id),
        )
        return counts


class ConversationRepository:
    def __init__(self, db: DatabaseManager):
        self.db = db

    def create_conversation(
        self,
        *,
        conversation_id: str,
        customer_id: str,
        title: str,
        issue_category: str,
    ) -> dict[str, Any]:
        now = utcnow_iso()
        self.db.execute(
            """
            INSERT INTO conversations (id, customer_id, title, status, issue_category, created_at, updated_at)
            VALUES (?, ?, ?, 'open', ?, ?, ?)
            """,
            (conversation_id, customer_id, title[:180], issue_category, now, now),
        )
        return self.get_by_id(conversation_id)  # type: ignore[return-value]

    def get_by_id(self, conversation_id: str) -> dict[str, Any] | None:
        return self.db.fetch_one("SELECT * FROM conversations WHERE id = ?", (conversation_id,))

    def list_for_customer(
        self,
        *,
        customer_id: str | None,
        search: str | None = None,
        issue_category: str | None = None,
        status: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        clauses: list[str] = []
        params: list[Any] = []
        if customer_id is not None:
            clauses.append("c.customer_id = ?")
            params.append(customer_id)
        if issue_category and issue_category != "all":
            clauses.append("c.issue_category = ?")
            params.append(issue_category)
        if status and status != "all":
            if status == "unresolved":
                clauses.append("c.status != 'resolved'")
            else:
                clauses.append("c.status = ?")
                params.append(status)
        if start_date:
            clauses.append("c.updated_at >= ?")
            params.append(start_date)
        if end_date:
            clauses.append("c.updated_at <= ?")
            params.append(end_date)
        if search and search.strip():
            like = f"%{search.strip()}%"
            clauses.append(
                "(c.title LIKE ? OR cp.full_name LIKE ? OR cp.email LIKE ? OR EXISTS "
                "(SELECT 1 FROM messages m WHERE m.conversation_id = c.id AND m.content LIKE ?))"
            )
            params.extend([like, like, like, like])

        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        total_row = self.db.fetch_one(
            f"SELECT COUNT(*) AS total FROM conversations c JOIN customer_profiles cp ON cp.id = c.customer_id {where}",
            tuple(params),
        )
        total = int((total_row or {}).get("total", 0))

        rows = self.db.fetch_all(
            f"""
            SELECT
                c.*,
                cp.full_name AS customer_name,
                cp.email AS customer_email,
                cp.bank_id AS customer_bank_id,
                (SELECT m.content FROM messages m WHERE m.conversation_id = c.id ORDER BY m.created_at DESC LIMIT 1) AS last_message,
                (SELECT i.status FROM issues i WHERE i.conversation_id = c.id ORDER BY i.updated_at DESC LIMIT 1) AS resolution_status
            FROM conversations c
            JOIN customer_profiles cp ON cp.id = c.customer_id
            {where}
            ORDER BY c.updated_at DESC
            LIMIT ? OFFSET ?
            """,
            tuple(params + [limit, offset]),
        )
        return rows, total

    def update_status(self, conversation_id: str, status: str, issue_category: str | None = None) -> None:
        now = utcnow_iso()
        closed_at = now if status == "resolved" else None
        if issue_category:
            self.db.execute(
                "UPDATE conversations SET status = ?, issue_category = ?, updated_at = ?, closed_at = COALESCE(?, closed_at) WHERE id = ?",
                (status, issue_category, now, closed_at, conversation_id),
            )
        else:
            self.db.execute(
                "UPDATE conversations SET status = ?, updated_at = ?, closed_at = COALESCE(?, closed_at) WHERE id = ?",
                (status, now, closed_at, conversation_id),
            )

    def add_message(
        self,
        *,
        message_id: str,
        conversation_id: str,
        customer_id: str,
        sender_type: str,
        content: str,
        issue_category: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = utcnow_iso()
        self.db.execute(
            """
            INSERT INTO messages (id, conversation_id, customer_id, sender_type, content, issue_category, metadata_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (message_id, conversation_id, customer_id, sender_type, content, issue_category, json.dumps(metadata or {}), now),
        )
        self.db.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now, conversation_id))
        return self.db.fetch_one("SELECT * FROM messages WHERE id = ?", (message_id,))  # type: ignore[return-value]

    def list_messages(self, conversation_id: str) -> list[dict[str, Any]]:
        return self.db.fetch_all(
            "SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at ASC",
            (conversation_id,),
        )


class IssueAndFeedbackRepository:
    def __init__(self, db: DatabaseManager):
        self.db = db

    def get_open_issue_for_conversation(self, conversation_id: str) -> dict[str, Any] | None:
        return self.db.fetch_one(
            "SELECT * FROM issues WHERE conversation_id = ? ORDER BY created_at DESC LIMIT 1",
            (conversation_id,),
        )

    def create_issue(
        self,
        *,
        issue_id: str,
        customer_id: str,
        conversation_id: str,
        title: str,
        category: str,
    ) -> dict[str, Any]:
        now = utcnow_iso()
        self.db.execute(
            """
            INSERT INTO issues (id, customer_id, conversation_id, title, category, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'open', ?, ?)
            """,
            (issue_id, customer_id, conversation_id, title[:200], category, now, now),
        )
        return self.db.fetch_one("SELECT * FROM issues WHERE id = ?", (issue_id,))  # type: ignore[return-value]

    def update_issue_status(self, issue_id: str, status: str) -> None:
        now = utcnow_iso()
        resolved_at = now if status == "resolved" else None
        self.db.execute(
            "UPDATE issues SET status = ?, updated_at = ?, resolved_at = COALESCE(?, resolved_at) WHERE id = ?",
            (status, now, resolved_at, issue_id),
        )

    def list_issues_for_customer(self, customer_id: str) -> list[dict[str, Any]]:
        return self.db.fetch_all(
            "SELECT * FROM issues WHERE customer_id = ? ORDER BY updated_at DESC",
            (customer_id,),
        )

    def create_recommendation(
        self,
        *,
        recommendation_id: str,
        conversation_id: str,
        issue_id: str,
        customer_id: str,
        message_id: str,
        recommended_action: str,
        reason: str,
        blocked_failed: list[str],
        confidence: str,
        clarification_required: bool,
        prevented_repeat_failure: bool,
    ) -> dict[str, Any]:
        now = utcnow_iso()
        self.db.execute(
            """
            INSERT INTO recommendations (
                id, conversation_id, issue_id, customer_id, message_id,
                recommended_action, reason, blocked_failed_json, confidence,
                clarification_required, prevented_repeat_failure, status, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ai_suggested', ?, ?)
            """,
            (
                recommendation_id,
                conversation_id,
                issue_id,
                customer_id,
                message_id,
                recommended_action,
                reason,
                json.dumps(blocked_failed),
                confidence,
                1 if clarification_required else 0,
                1 if prevented_repeat_failure else 0,
                now,
                now,
            ),
        )
        return self.get_recommendation(recommendation_id)  # type: ignore[return-value]

    def get_recommendation(self, recommendation_id: str) -> dict[str, Any] | None:
        return self.db.fetch_one("SELECT * FROM recommendations WHERE id = ?", (recommendation_id,))

    def list_recommendations_for_conversation(self, conversation_id: str) -> list[dict[str, Any]]:
        return self.db.fetch_all(
            "SELECT * FROM recommendations WHERE conversation_id = ? ORDER BY created_at ASC",
            (conversation_id,),
        )

    def find_feedback_by_idempotency(self, idempotency_key: str) -> dict[str, Any] | None:
        return self.db.fetch_one(
            "SELECT * FROM feedback_events WHERE idempotency_key = ?",
            (idempotency_key,),
        )

    def find_existing_feedback(self, recommendation_id: str, outcome: str) -> dict[str, Any] | None:
        return self.db.fetch_one(
            "SELECT * FROM feedback_events WHERE recommendation_id = ? AND outcome = ?",
            (recommendation_id, outcome),
        )

    def record_feedback_and_outcome(
        self,
        *,
        feedback_id: str,
        recommendation_id: str,
        conversation_id: str,
        issue_id: str,
        customer_id: str,
        solution_text: str,
        outcome: str,
        customer_statement: str | None,
        idempotency_key: str | None,
    ) -> dict[str, Any]:
        now = utcnow_iso()
        self.db.execute(
            """
            INSERT INTO feedback_events (
                id, recommendation_id, conversation_id, issue_id, customer_id,
                outcome, customer_statement, idempotency_key, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                feedback_id,
                recommendation_id,
                conversation_id,
                issue_id,
                customer_id,
                outcome,
                customer_statement,
                idempotency_key,
                now,
            ),
        )
        self.db.execute(
            "UPDATE recommendations SET status = ?, updated_at = ? WHERE id = ?",
            (outcome, now, recommendation_id),
        )

        if outcome in {"attempted", "failed", "successful"}:
            existing = self.db.fetch_one(
                "SELECT id FROM verified_outcomes WHERE recommendation_id = ?",
                (recommendation_id,),
            )
            if existing:
                self.db.execute(
                    """
                    UPDATE verified_outcomes
                    SET outcome_status = ?, customer_statement = ?, verified_at = ?
                    WHERE recommendation_id = ?
                    """,
                    (outcome, customer_statement, now, recommendation_id),
                )
            else:
                self.db.execute(
                    """
                    INSERT INTO verified_outcomes (
                        id, customer_id, issue_id, recommendation_id, solution_text,
                        outcome_status, evidence_source, customer_statement, verified_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, 'customer_feedback', ?, ?)
                    """,
                    (new_id("vo"), customer_id, issue_id, recommendation_id, solution_text, outcome, customer_statement, now),
                )
        return self.db.fetch_one("SELECT * FROM feedback_events WHERE id = ?", (feedback_id,))  # type: ignore[return-value]

    def list_verified_outcomes_for_customer(self, customer_id: str) -> list[dict[str, Any]]:
        return self.db.fetch_all(
            "SELECT * FROM verified_outcomes WHERE customer_id = ? ORDER BY verified_at DESC",
            (customer_id,),
        )


class AuditRepository:
    def __init__(self, db: DatabaseManager):
        self.db = db

    def log_event(
        self,
        *,
        event_type: str,
        resource_type: str,
        resource_id: str | None = None,
        actor_user_id: str | None = None,
        customer_id: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        self.db.execute(
            """
            INSERT INTO audit_events (
                id, actor_user_id, customer_id, event_type, resource_type,
                resource_id, detail_json, request_id, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_id("aud"),
                actor_user_id,
                customer_id,
                event_type,
                resource_type,
                resource_id,
                json.dumps(detail or {}),
                request_id_var.get("-"),
                utcnow_iso(),
            ),
        )


class WorkspaceSettingsRepository:
    def __init__(self, db: DatabaseManager):
        self.db = db

    def get_all(self) -> dict[str, Any]:
        rows = self.db.fetch_all("SELECT key, value_json FROM workspace_settings")
        out: dict[str, Any] = {}
        for r in rows:
            try:
                out[r["key"]] = json.loads(r["value_json"])
            except Exception:
                out[r["key"]] = r["value_json"]
        return out

    def set_many(self, values: dict[str, Any]) -> dict[str, Any]:
        now = utcnow_iso()
        for key, val in values.items():
            encoded = json.dumps(val)
            existing = self.db.fetch_one("SELECT key FROM workspace_settings WHERE key = ?", (key,))
            if existing:
                self.db.execute(
                    "UPDATE workspace_settings SET value_json = ?, updated_at = ? WHERE key = ?",
                    (encoded, now, key),
                )
            else:
                self.db.execute(
                    "INSERT INTO workspace_settings (key, value_json, updated_at) VALUES (?, ?, ?)",
                    (key, encoded, now),
                )
        return self.get_all()


class ResolutionDNARepository:
    """Parameterized persistence for issue fingerprints, attempts, issue links, and patterns."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def upsert_fingerprint(
        self,
        *,
        fingerprint_id: str,
        customer_id: str,
        issue_id: str,
        conversation_id: str,
        issue_category: str,
        primary_issue: str,
        product_app: str | None,
        symptoms: list[str],
        error_codes: list[str],
        environment: dict[str, Any],
        trigger_condition: str | None,
        frequency: str,
        severity: str,
        fingerprint_hash: str,
    ) -> dict[str, Any]:
        now = utcnow_iso()
        existing_for_issue = self.db.fetch_one(
            "SELECT * FROM issue_fingerprints WHERE customer_id = ? AND issue_id = ?",
            (customer_id, issue_id),
        )
        prior_hash_stats = self.db.fetch_one(
            """
            SELECT COUNT(*) AS cnt, MIN(first_seen_at) AS first_seen
            FROM issue_fingerprints
            WHERE customer_id = ? AND fingerprint_hash = ?
            """,
            (customer_id, fingerprint_hash),
        )
        prior_cnt = int((prior_hash_stats or {}).get("cnt") or 0)
        first_seen = (prior_hash_stats or {}).get("first_seen") or now

        if existing_for_issue:
            self.db.execute(
                """
                UPDATE issue_fingerprints
                SET issue_category = ?, primary_issue = ?, product_app = ?,
                    symptoms_json = ?, error_codes_json = ?, environment_json = ?,
                    trigger_condition = ?, frequency = ?, severity = ?,
                    fingerprint_hash = ?, occurrence_count = ?,
                    last_seen_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    issue_category,
                    primary_issue,
                    product_app,
                    json.dumps(symptoms),
                    json.dumps(error_codes),
                    json.dumps(environment),
                    trigger_condition,
                    frequency,
                    severity,
                    fingerprint_hash,
                    max(1, prior_cnt),
                    now,
                    now,
                    existing_for_issue["id"],
                ),
            )
            return self.db.fetch_one("SELECT * FROM issue_fingerprints WHERE id = ?", (existing_for_issue["id"],))  # type: ignore[return-value]

        occ = prior_cnt + 1
        self.db.execute(
            """
            INSERT INTO issue_fingerprints (
                id, customer_id, issue_id, conversation_id, issue_category, primary_issue,
                product_app, symptoms_json, error_codes_json, environment_json,
                trigger_condition, frequency, severity, fingerprint_hash,
                occurrence_count, first_seen_at, last_seen_at, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fingerprint_id,
                customer_id,
                issue_id,
                conversation_id,
                issue_category,
                primary_issue,
                product_app,
                json.dumps(symptoms),
                json.dumps(error_codes),
                json.dumps(environment),
                trigger_condition,
                frequency,
                severity,
                fingerprint_hash,
                occ,
                first_seen,
                now,
                now,
                now,
            ),
        )
        return self.db.fetch_one("SELECT * FROM issue_fingerprints WHERE id = ?", (fingerprint_id,))  # type: ignore[return-value]

    def list_fingerprints_for_customer(self, customer_id: str) -> list[dict[str, Any]]:
        return self.db.fetch_all(
            "SELECT * FROM issue_fingerprints WHERE customer_id = ? ORDER BY last_seen_at DESC",
            (customer_id,),
        )

    def create_or_get_attempt(
        self,
        *,
        attempt_id: str,
        customer_id: str,
        issue_id: str,
        ticket_id: str,
        recommendation_id: str | None,
        fingerprint_id: str | None,
        proposed_solution: str,
        actual_action_performed: str | None = None,
        environment: dict[str, Any] | None = None,
        expected_outcome: str | None = None,
        customer_feedback: str | None = None,
        outcome_state: str = "suggested",
        evidence: list[str] | None = None,
        confidence: float = 0.5,
        risk_level: str = "low",
        requires_confirmation: bool = False,
        issue_returned: bool = False,
        idempotency_key: str | None = None,
    ) -> tuple[dict[str, Any], bool]:
        if idempotency_key:
            dup = self.db.fetch_one(
                "SELECT * FROM resolution_attempts WHERE idempotency_key = ?",
                (idempotency_key,),
            )
            if dup:
                return dup, True
        if recommendation_id:
            dup_rec = self.db.fetch_one(
                "SELECT * FROM resolution_attempts WHERE recommendation_id = ?",
                (recommendation_id,),
            )
            if dup_rec:
                return dup_rec, True

        now = utcnow_iso()
        self.db.execute(
            """
            INSERT INTO resolution_attempts (
                id, customer_id, issue_id, ticket_id, recommendation_id, fingerprint_id,
                proposed_solution, actual_action_performed, environment_json,
                expected_outcome, customer_feedback, outcome_state, evidence_json,
                confidence, risk_level, requires_confirmation, issue_returned,
                idempotency_key, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                attempt_id,
                customer_id,
                issue_id,
                ticket_id,
                recommendation_id,
                fingerprint_id,
                proposed_solution,
                actual_action_performed,
                json.dumps(environment or {}),
                expected_outcome,
                customer_feedback,
                outcome_state,
                json.dumps(evidence or []),
                round(float(confidence), 4),
                risk_level,
                1 if requires_confirmation else 0,
                1 if issue_returned else 0,
                idempotency_key,
                now,
                now,
            ),
        )
        created = self.db.fetch_one("SELECT * FROM resolution_attempts WHERE id = ?", (attempt_id,))
        return created, False  # type: ignore[return-value]

    def update_attempt_outcome(
        self,
        *,
        recommendation_id: str | None = None,
        attempt_id: str | None = None,
        outcome_state: str,
        customer_feedback: str | None = None,
        actual_action_performed: str | None = None,
        evidence_item: str | None = None,
        issue_returned: bool | None = None,
        superseded_by: str | None = None,
    ) -> dict[str, Any] | None:
        if recommendation_id:
            row = self.db.fetch_one("SELECT * FROM resolution_attempts WHERE recommendation_id = ?", (recommendation_id,))
        elif attempt_id:
            row = self.db.fetch_one("SELECT * FROM resolution_attempts WHERE id = ?", (attempt_id,))
        else:
            return None
        if not row:
            return None

        now = utcnow_iso()
        evidence = json.loads(row.get("evidence_json") or "[]")
        if evidence_item and evidence_item not in evidence:
            evidence.append(evidence_item)
        new_returned = row.get("issue_returned", 0) if issue_returned is None else (1 if issue_returned else 0)
        self.db.execute(
            """
            UPDATE resolution_attempts
            SET outcome_state = ?,
                customer_feedback = COALESCE(?, customer_feedback),
                actual_action_performed = COALESCE(?, actual_action_performed),
                evidence_json = ?,
                issue_returned = ?,
                superseded_by = COALESCE(?, superseded_by),
                updated_at = ?
            WHERE id = ?
            """,
            (
                outcome_state,
                customer_feedback,
                actual_action_performed,
                json.dumps(evidence),
                new_returned,
                superseded_by,
                now,
                row["id"],
            ),
        )
        return self.db.fetch_one("SELECT * FROM resolution_attempts WHERE id = ?", (row["id"],))

    def mark_issue_attempts_returned(self, customer_id: str, issue_id: str, note: str) -> int:
        rows = self.db.fetch_all(
            "SELECT * FROM resolution_attempts WHERE customer_id = ? AND issue_id = ?",
            (customer_id, issue_id),
        )
        updated = 0
        now = utcnow_iso()
        for row in rows:
            next_state = row["outcome_state"]
            if next_state == "confirmed_successful":
                next_state = "temporarily_successful"
            evidence = json.loads(row.get("evidence_json") or "[]")
            if note and note not in evidence:
                evidence.append(note)
            self.db.execute(
                """
                UPDATE resolution_attempts
                SET outcome_state = ?, issue_returned = 1, evidence_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (next_state, json.dumps(evidence), now, row["id"]),
            )
            updated += 1
        return updated

    def list_attempts_for_customer(self, customer_id: str) -> list[dict[str, Any]]:
        return self.db.fetch_all(
            "SELECT * FROM resolution_attempts WHERE customer_id = ? ORDER BY created_at DESC",
            (customer_id,),
        )

    def upsert_issue_link(
        self,
        *,
        link_id: str,
        customer_id: str,
        source_issue_id: str,
        target_issue_id: str,
        classification: str,
        confidence: float,
        evidence: list[str],
    ) -> dict[str, Any]:
        existing = self.db.fetch_one(
            """
            SELECT * FROM issue_links
            WHERE customer_id = ? AND source_issue_id = ? AND target_issue_id = ? AND classification = ?
            """,
            (customer_id, source_issue_id, target_issue_id, classification),
        )
        if existing:
            return existing
        now = utcnow_iso()
        self.db.execute(
            """
            INSERT INTO issue_links (
                id, customer_id, source_issue_id, target_issue_id,
                classification, confidence, evidence_json, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                link_id,
                customer_id,
                source_issue_id,
                target_issue_id,
                classification,
                round(float(confidence), 4),
                json.dumps(evidence),
                now,
            ),
        )
        return self.db.fetch_one("SELECT * FROM issue_links WHERE id = ?", (link_id,))  # type: ignore[return-value]

    def list_issue_links_for_customer(self, customer_id: str) -> list[dict[str, Any]]:
        return self.db.fetch_all(
            "SELECT * FROM issue_links WHERE customer_id = ? ORDER BY created_at DESC",
            (customer_id,),
        )

    def upsert_pattern(
        self,
        *,
        pattern_id: str,
        customer_id: str,
        fingerprint_hash: str,
        pattern_type: str,
        epistemic_status: str,
        summary: str,
        evidence: list[str],
        occurrence_count: int,
    ) -> dict[str, Any]:
        now = utcnow_iso()
        existing = self.db.fetch_one(
            """
            SELECT * FROM resolution_patterns
            WHERE customer_id = ? AND fingerprint_hash = ? AND pattern_type = ? AND summary = ?
            """,
            (customer_id, fingerprint_hash, pattern_type, summary),
        )
        if existing:
            self.db.execute(
                """
                UPDATE resolution_patterns
                SET epistemic_status = ?, evidence_json = ?, occurrence_count = ?, updated_at = ?
                WHERE id = ?
                """,
                (epistemic_status, json.dumps(evidence), occurrence_count, now, existing["id"]),
            )
            return self.db.fetch_one("SELECT * FROM resolution_patterns WHERE id = ?", (existing["id"],))  # type: ignore[return-value]

        self.db.execute(
            """
            INSERT INTO resolution_patterns (
                id, customer_id, fingerprint_hash, pattern_type,
                epistemic_status, summary, evidence_json, occurrence_count, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                pattern_id,
                customer_id,
                fingerprint_hash,
                pattern_type,
                epistemic_status,
                summary,
                json.dumps(evidence),
                occurrence_count,
                now,
            ),
        )
        return self.db.fetch_one("SELECT * FROM resolution_patterns WHERE id = ?", (pattern_id,))  # type: ignore[return-value]

    def list_patterns_for_customer(self, customer_id: str) -> list[dict[str, Any]]:
        return self.db.fetch_all(
            "SELECT * FROM resolution_patterns WHERE customer_id = ? ORDER BY occurrence_count DESC, updated_at DESC",
            (customer_id,),
        )


_KB_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "have", "your", "still",
    "what", "when", "where", "which", "how", "why", "can", "could", "would", "should",
    "issue", "problem", "error", "help", "please", "tried", "not", "working", "already",
    "మరియు", "కానీ", "ఉంది", "లేదు", "అంటే", "ఏమిటి", "ఏంటి", "ఎలా", "ఎందుకు",
    "చెప్పండి", "చెప్పు", "నాకు", "ఇది", "అది", "ఒక", "చాలా", "ఇంకా",
}


def _tokenize_kb(text: str) -> set[str]:
    raw = (text or "").lower()
    ascii_tokens = re.findall(r"[a-z0-9_]{3,}", raw)
    telugu_raw = re.findall(r"[\u0C00-\u0C7F\u200c\u200d]{2,}", raw)
    telugu_tokens: set[str] = set()
    for tok in telugu_raw:
        telugu_tokens.add(tok)
        stripped = tok.replace("\u200c", "").replace("\u200d", "")
        if len(stripped) >= 2:
            telugu_tokens.add(stripped)
    return {
        tok
        for tok in (*ascii_tokens, *telugu_tokens)
        if tok not in _KB_STOPWORDS
    }


class KnowledgeRepository:
    """Data access and relevance retrieval for Knowledge Base articles and FAQs."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    @staticmethod
    def _deserialize(row: dict[str, Any]) -> dict[str, Any]:
        item = dict(row)
        item["steps"] = json.loads(item.pop("steps_json", None) or "[]")
        item["symptom_keywords"] = json.loads(item.pop("symptom_keywords_json", None) or "[]")
        return item

    def list_articles(
        self,
        *,
        q: str | None = None,
        category: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if category and category != "all":
            clauses.append("category = ?")
            params.append(category)
        if q and q.strip():
            like = f"%{q.strip()}%"
            clauses.append("(title LIKE ? OR summary LIKE ? OR symptom_keywords_json LIKE ?)")
            params.extend([like, like, like])
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = self.db.fetch_all(
            f"SELECT * FROM knowledge_articles {where} ORDER BY updated_at DESC",
            tuple(params),
        )
        return [self._deserialize(r) for r in rows]

    def create_article(
        self,
        *,
        article_id: str,
        title: str,
        category: str,
        product_version: str | None,
        summary: str,
        steps: list[str],
        symptom_keywords: list[str],
    ) -> dict[str, Any]:
        now = utcnow_iso()
        self.db.execute(
            """
            INSERT INTO knowledge_articles
                (id, title, category, product_version, symptom_keywords_json, steps_json, summary, verified_count, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
            """,
            (
                article_id,
                title.strip(),
                category.strip(),
                (product_version or "All").strip(),
                json.dumps(symptom_keywords),
                json.dumps(steps),
                summary.strip(),
                now,
                now,
            ),
        )
        row = self.db.fetch_one("SELECT * FROM knowledge_articles WHERE id = ?", (article_id,))
        return self._deserialize(row or {})

    def retrieve_relevant(
        self,
        query: str,
        *,
        issue_category: str | None = None,
        prior_context_text: str | None = None,
        limit: int = 3,
    ) -> list[dict[str, Any]]:
        """Score and return Knowledge Base playbooks/FAQs matching query, category, and prior context."""
        articles = self.list_articles()
        if not articles:
            return []

        from app.agents.issue_classifier import extract_bilingual_search_terms

        bilingual_terms = extract_bilingual_search_terms(query)
        expanded_query = " ".join(part for part in (query or "", " ".join(bilingual_terms)) if part).strip()
        query_lower = expanded_query.lower()
        query_tokens = _tokenize_kb(expanded_query)
        prior_tokens = _tokenize_kb(prior_context_text or "")
        scored: list[dict[str, Any]] = []

        for art in articles:
            score = 0.0
            matched_keywords: list[str] = []
            art_cat = str(art.get("category") or "").lower()

            if issue_category and issue_category != "general_inquiry" and art_cat == issue_category.lower():
                score += 3.0

            keywords = [str(k).strip().lower() for k in art.get("symptom_keywords") or [] if str(k).strip()]
            for kw in keywords:
                if kw in query_lower:
                    score += 2.5
                    matched_keywords.append(kw)
                elif kw in query_tokens:
                    score += 2.0
                    matched_keywords.append(kw)
                elif prior_context_text and kw in prior_context_text.lower():
                    score += 1.0
                    matched_keywords.append(f"prior:{kw}")

            title_tokens = _tokenize_kb(art.get("title") or "")
            summary_tokens = _tokenize_kb(art.get("summary") or "")
            steps_tokens = _tokenize_kb(" ".join(str(s) for s in art.get("steps") or []))

            score += 1.8 * len(query_tokens & title_tokens)
            score += 1.1 * len(query_tokens & summary_tokens)
            score += 0.7 * len(query_tokens & steps_tokens)

            if prior_tokens:
                score += 0.6 * len(prior_tokens & title_tokens)
                score += 0.4 * len(prior_tokens & summary_tokens)

            if score < 2.0:
                continue

            verified_bonus = min(1.0, float(art.get("verified_count") or 0) * 0.1)
            art_copy = dict(art)
            art_copy["match_score"] = round(score + verified_bonus, 2)
            art_copy["matched_keywords"] = list(dict.fromkeys(matched_keywords))[:6]
            scored.append(art_copy)

        scored.sort(key=lambda a: (a["match_score"], a.get("verified_count", 0)), reverse=True)
        return scored[: max(1, limit)]

    def learn_from_resolution(
        self,
        *,
        title: str,
        category: str,
        summary: str,
        steps: list[str],
        symptom_keywords: list[str],
        product_version: str = "Auto-Learned",
        increment_verified: bool = True,
    ) -> dict[str, Any] | None:
        """Autonomously distill or reinforce a reusable Knowledge Base article from verified outcomes or research."""
        clean_title = " ".join((title or "").split())[:140].strip()
        clean_summary = " ".join((summary or "").split())[:500].strip()
        clean_steps = [" ".join(str(s).split())[:320].strip() for s in (steps or []) if str(s).strip()][:5]
        if len(clean_title) < 5 or (not clean_summary and not clean_steps):
            return None

        from app.agents.issue_classifier import extract_bilingual_search_terms

        merged_keywords: list[str] = []
        seen_kw: set[str] = set()
        for raw_kw in [*(symptom_keywords or []), *extract_bilingual_search_terms(f"{clean_title} {clean_summary}")]:
            kw = " ".join(str(raw_kw).strip().lower().split())[:48]
            if len(kw) < 2 or kw in _KB_STOPWORDS or kw in seen_kw:
                continue
            seen_kw.add(kw)
            merged_keywords.append(kw)
            if len(merged_keywords) >= 16:
                break

        cat = (category or "general_inquiry").strip() or "general_inquiry"
        new_title_tokens = _tokenize_kb(clean_title)
        existing_articles = self.list_articles(category=cat if cat != "general_inquiry" else None)
        best_match: dict[str, Any] | None = None
        best_overlap = 0
        for art in existing_articles:
            art_title = str(art.get("title") or "").strip()
            if art_title.lower() == clean_title.lower():
                best_match = art
                break
            art_title_tokens = _tokenize_kb(art_title)
            title_overlap = len(new_title_tokens & art_title_tokens)
            art_kws = {str(k).strip().lower() for k in (art.get("symptom_keywords") or []) if str(k).strip()}
            kw_overlap = len(set(merged_keywords) & art_kws)
            if title_overlap >= max(2, len(new_title_tokens) // 2 + 1) or (title_overlap >= 1 and kw_overlap >= 2):
                score = title_overlap * 2 + kw_overlap
                if score > best_overlap:
                    best_overlap = score
                    best_match = art

        now = utcnow_iso()
        if best_match is not None:
            combined_kws = list(
                dict.fromkeys(
                    [str(k).strip().lower() for k in (best_match.get("symptom_keywords") or []) if str(k).strip()]
                    + merged_keywords
                )
            )[:18]
            next_verified = int(best_match.get("verified_count") or 0) + (1 if increment_verified else 0)
            self.db.execute(
                """
                UPDATE knowledge_articles
                SET symptom_keywords_json = ?, verified_count = ?, updated_at = ?
                WHERE id = ?
                """,
                (json.dumps(combined_kws), next_verified, now, best_match["id"]),
            )
            row = self.db.fetch_one("SELECT * FROM knowledge_articles WHERE id = ?", (best_match["id"],))
            return self._deserialize(row or {})

        article_id = new_id("kb_auto")
        initial_verified = 1 if increment_verified else 0
        self.db.execute(
            """
            INSERT INTO knowledge_articles
                (id, title, category, product_version, symptom_keywords_json, steps_json, summary, verified_count, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                article_id,
                clean_title,
                cat,
                (product_version or "Auto-Learned").strip(),
                json.dumps(merged_keywords),
                json.dumps(clean_steps or [clean_summary]),
                clean_summary or clean_title,
                initial_verified,
                now,
                now,
            ),
        )
        row = self.db.fetch_one("SELECT * FROM knowledge_articles WHERE id = ?", (article_id,))
        return self._deserialize(row or {})

    @staticmethod
    def format_for_prompt(articles: list[dict[str, Any]]) -> str:
        """Render retrieved KB articles into a structured prompt block."""
        if not articles:
            return "No matching internal Knowledge Base playbooks or FAQs found for this query."
        blocks: list[str] = []
        for idx, art in enumerate(articles, start=1):
            steps = art.get("steps") or []
            steps_text = "\n".join(f"   {i}. {st}" for i, st in enumerate(steps, start=1)) if steps else "   (No step list)"
            kw_note = f" | matched={', '.join(art['matched_keywords'])}" if art.get("matched_keywords") else ""
            blocks.append(
                f"{idx}. [KB #{art.get('id')} | category={art.get('category')} | version={art.get('product_version') or 'All'} | score={art.get('match_score', 0)}{kw_note}]\n"
                f"   Title: {art.get('title')}\n"
                f"   Summary: {art.get('summary')}\n"
                f"   Documented Steps:\n{steps_text}"
            )
        return "\n\n".join(blocks)
