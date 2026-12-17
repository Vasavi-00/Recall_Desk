"""Memory Confidence & Truth Engine managing provenance, conflict resolution, and staleness."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from app.database.connection import DatabaseManager, utcnow_iso
from app.database.repositories import new_id

TruthStatus = Literal[
    "confirmed",
    "customer_reported",
    "system_observed",
    "inferred",
    "unverified",
    "outdated",
    "contradicted",
]


def _is_stale(updated_at: str | None, stale_after_days: int) -> bool:
    if not updated_at or stale_after_days <= 0:
        return False
    try:
        dt = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - dt) > timedelta(days=stale_after_days)
    except Exception:
        return False


class MemoryTruthEngine:
    """Tracks fact provenance, 7-state verification classification, and conflict detection."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def record_fact(
        self,
        *,
        customer_id: str,
        subject_key: str,
        fact_text: str,
        truth_status: TruthStatus = "customer_reported",
        source: str = "customer_statement",
        confidence: float = 0.8,
        evidence_ref: str | None = None,
        stale_after_days: int = 90,
    ) -> dict[str, Any]:
        now = utcnow_iso()
        norm_text = " ".join((fact_text or "").split())
        existing = self.db.fetch_all(
            """
            SELECT * FROM memory_truth_records
            WHERE customer_id = ? AND subject_key = ? AND truth_status NOT IN ('outdated', 'contradicted')
            ORDER BY updated_at DESC
            """,
            (customer_id, subject_key),
        )
        conflicts_with_id: str | None = None
        for row in existing:
            if row["fact_text"].strip().lower() == norm_text.lower():
                self.db.execute(
                    """
                    UPDATE memory_truth_records
                    SET truth_status = ?, source = ?, confidence = ?, evidence_ref = COALESCE(?, evidence_ref), updated_at = ?
                    WHERE id = ?
                    """,
                    (truth_status, source, round(float(confidence), 3), evidence_ref, now, row["id"]),
                )
                return self.db.fetch_one("SELECT * FROM memory_truth_records WHERE id = ?", (row["id"],))  # type: ignore[return-value]

            # Contradicting or superseding value for the same subject_key!
            conflicts_with_id = row["id"]
            next_old_status = "contradicted" if truth_status == row["truth_status"] else "outdated"
            self.db.execute(
                "UPDATE memory_truth_records SET truth_status = ?, updated_at = ? WHERE id = ?",
                (next_old_status, now, row["id"]),
            )

        rec_id = new_id("tr")
        self.db.execute(
            """
            INSERT INTO memory_truth_records (
                id, customer_id, subject_key, fact_text, truth_status,
                source, confidence, evidence_ref, conflicts_with_id,
                stale_after_days, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                rec_id,
                customer_id,
                subject_key,
                norm_text,
                truth_status,
                source,
                round(float(confidence), 3),
                evidence_ref,
                conflicts_with_id,
                stale_after_days,
                now,
                now,
            ),
        )
        return self.db.fetch_one("SELECT * FROM memory_truth_records WHERE id = ?", (rec_id,))  # type: ignore[return-value]

    def list_facts(self, customer_id: str) -> list[dict[str, Any]]:
        rows = self.db.fetch_all(
            "SELECT * FROM memory_truth_records WHERE customer_id = ? ORDER BY updated_at DESC",
            (customer_id,),
        )
        out: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["is_stale"] = _is_stale(r.get("updated_at"), int(r.get("stale_after_days") or 90))
            out.append(item)
        return out

    def correct_fact(
        self,
        *,
        customer_id: str,
        fact_id: str | None = None,
        subject_key: str | None = None,
        new_fact_text: str,
        actor_label: str = "support_staff",
    ) -> dict[str, Any]:
        key = subject_key or "staff_correction"
        if fact_id:
            row = self.db.fetch_one(
                "SELECT * FROM memory_truth_records WHERE id = ? AND customer_id = ?",
                (fact_id, customer_id),
            )
            if row:
                key = row["subject_key"]
                self.db.execute(
                    "UPDATE memory_truth_records SET truth_status = 'outdated', updated_at = ? WHERE id = ?",
                    (utcnow_iso(), fact_id),
                )
        return self.record_fact(
            customer_id=customer_id,
            subject_key=key,
            fact_text=new_fact_text,
            truth_status="confirmed",
            source=f"staff_verified:{actor_label}",
            confidence=0.98,
        )
