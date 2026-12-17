"""Promise Ledger managing explicit commitments, due dates, overdue detection, and realtime events."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from app.core.exceptions import AuthorizationError, NotFoundError, ValidationError
from app.core.security import AuthenticatedActor
from app.database.connection import DatabaseManager, utcnow_iso
from app.database.repositories import AuditRepository, CustomerRepository, new_id
from app.realtime.event_bus import RealtimeEventBus, get_event_bus

PromiseStatus = Literal["PENDING", "IN_PROGRESS", "COMPLETED", "OVERDUE", "CANCELLED"]


class PromiseLedgerService:
    """Explicit customer commitment management with overdue checks and RBAC isolation."""

    def __init__(self, db: DatabaseManager, event_bus: RealtimeEventBus | None = None):
        self.db = db
        self.customers = CustomerRepository(db)
        self.audit = AuditRepository(db)
        self.bus = event_bus or get_event_bus()

    def refresh_overdue(self, customer_id: str | None = None) -> int:
        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()
        if customer_id:
            rows = self.db.fetch_all(
                "SELECT * FROM promises WHERE customer_id = ? AND status IN ('PENDING', 'IN_PROGRESS') AND due_at IS NOT NULL",
                (customer_id,),
            )
        else:
            rows = self.db.fetch_all(
                "SELECT * FROM promises WHERE status IN ('PENDING', 'IN_PROGRESS') AND due_at IS NOT NULL"
            )
        changed = 0
        for row in rows:
            try:
                due_dt = datetime.fromisoformat(str(row["due_at"]).replace("Z", "+00:00"))
                if due_dt.tzinfo is None:
                    due_dt = due_dt.replace(tzinfo=timezone.utc)
                if due_dt < now:
                    self.db.execute(
                        "UPDATE promises SET status = 'OVERDUE', updated_at = ? WHERE id = ?",
                        (now_iso, row["id"]),
                    )
                    changed += 1
                    self.bus.publish(
                        event_type="promise.updated",
                        customer_id=row["customer_id"],
                        conversation_id=row.get("conversation_id"),
                        data={"promise_id": row["id"], "status": "OVERDUE"},
                        db=self.db,
                    )
            except Exception:
                continue
        return changed

    def list_promises(
        self,
        actor: AuthenticatedActor,
        *,
        customer_id: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        if actor.role != "admin":
            target_customer = actor.customer_id
            if not target_customer:
                return []
        else:
            target_customer = customer_id

        self.refresh_overdue(target_customer)
        clauses: list[str] = []
        params: list[Any] = []
        if target_customer:
            clauses.append("p.customer_id = ?")
            params.append(target_customer)
        if status and status != "ALL":
            clauses.append("p.status = ?")
            params.append(status)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        return self.db.fetch_all(
            f"""
            SELECT p.*, cp.full_name AS customer_name, cp.email AS customer_email
            FROM promises p
            JOIN customer_profiles cp ON cp.id = p.customer_id
            {where}
            ORDER BY CASE p.status WHEN 'OVERDUE' THEN 0 WHEN 'PENDING' THEN 1 WHEN 'IN_PROGRESS' THEN 2 ELSE 3 END, p.created_at DESC
            """,
            tuple(params),
        )

    def create_promise(
        self,
        actor: AuthenticatedActor,
        *,
        customer_id: str,
        promise_text: str,
        responsible_team: str = "Customer Support",
        responsible_owner: str | None = None,
        conversation_id: str | None = None,
        issue_id: str | None = None,
        due_at: str | None = None,
        confirmed: bool = True,
    ) -> dict[str, Any]:
        if not confirmed:
            raise ValidationError("Explicit confirmation is required before recording a commitment")
        if actor.role != "admin" and actor.customer_id != customer_id:
            raise AuthorizationError("Cannot create promises for another customer")
        if not promise_text or not promise_text.strip():
            raise ValidationError("Promise description is required")
        if not self.customers.get_by_id(customer_id):
            raise NotFoundError("Customer not found")

        pid = new_id("prm")
        now = utcnow_iso()
        self.db.execute(
            """
            INSERT INTO promises (
                id, customer_id, conversation_id, issue_id, promise_text,
                responsible_team, responsible_owner, status, due_at,
                confirmed_by_actor, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, 'PENDING', ?, 1, ?, ?)
            """,
            (
                pid,
                customer_id,
                conversation_id,
                issue_id,
                promise_text.strip(),
                responsible_team.strip() or "Customer Support",
                (responsible_owner or actor.full_name).strip(),
                due_at,
                now,
                now,
            ),
        )
        self.audit.log_event(
            event_type="promise.created",
            resource_type="promise",
            resource_id=pid,
            actor_user_id=actor.user_id,
            customer_id=customer_id,
            detail={"responsible_team": responsible_team, "due_at": due_at},
        )
        row = self.db.fetch_one(
            """
            SELECT p.*, cp.full_name AS customer_name, cp.email AS customer_email
            FROM promises p JOIN customer_profiles cp ON cp.id = p.customer_id
            WHERE p.id = ?
            """,
            (pid,),
        )
        self.bus.publish(
            event_type="promise.created",
            customer_id=customer_id,
            conversation_id=conversation_id,
            data={"promise_id": pid, "promise_text": promise_text.strip(), "status": "PENDING"},
            db=self.db,
        )
        return row  # type: ignore[return-value]

    def update_promise(
        self,
        actor: AuthenticatedActor,
        *,
        promise_id: str,
        status: PromiseStatus,
        fulfillment_evidence: str | None = None,
    ) -> dict[str, Any]:
        row = self.db.fetch_one("SELECT * FROM promises WHERE id = ?", (promise_id,))
        if not row:
            raise NotFoundError("Promise not found")
        if actor.role != "admin" and actor.customer_id != row["customer_id"]:
            raise AuthorizationError("Cannot update another customer's promise")
        now = utcnow_iso()
        self.db.execute(
            """
            UPDATE promises
            SET status = ?, fulfillment_evidence = COALESCE(?, fulfillment_evidence), updated_at = ?
            WHERE id = ?
            """,
            (status, fulfillment_evidence, now, promise_id),
        )
        self.audit.log_event(
            event_type="promise.updated",
            resource_type="promise",
            resource_id=promise_id,
            actor_user_id=actor.user_id,
            customer_id=row["customer_id"],
            detail={"status": status},
        )
        updated = self.db.fetch_one(
            """
            SELECT p.*, cp.full_name AS customer_name, cp.email AS customer_email
            FROM promises p JOIN customer_profiles cp ON cp.id = p.customer_id
            WHERE p.id = ?
            """,
            (promise_id,),
        )
        self.bus.publish(
            event_type="promise.updated",
            customer_id=row["customer_id"],
            conversation_id=row.get("conversation_id"),
            data={"promise_id": promise_id, "status": status},
            db=self.db,
        )
        return updated  # type: ignore[return-value]
