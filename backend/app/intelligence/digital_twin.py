"""Customer Digital Twin unifying identity, environment, Effort Shield, Truth Engine, and DNA."""

from __future__ import annotations

import json
from typing import Any

from app.core.exceptions import AuthorizationError, NotFoundError
from app.core.security import AuthenticatedActor
from app.database.connection import DatabaseManager
from app.database.repositories import (
    ConversationRepository,
    CustomerRepository,
    IssueAndFeedbackRepository,
)
from app.intelligence.effort_shield import EffortAndFrustrationEngine
from app.intelligence.promise_ledger import PromiseLedgerService
from app.intelligence.truth_engine import MemoryTruthEngine
from app.memory.memory import HindsightMemoryClient, get_memory_client
from app.resolution_dna.manager import ResolutionDNAManager


class CustomerDigitalTwinService:
    """Assembles the continuously updated Customer Digital Twin from verified DB & Hindsight."""

    def __init__(self, db: DatabaseManager, memory_client: HindsightMemoryClient | None = None):
        self.db = db
        self.memory_client = memory_client or get_memory_client()
        self.customers = CustomerRepository(db)
        self.conversations = ConversationRepository(db)
        self.issues = IssueAndFeedbackRepository(db)
        self.effort = EffortAndFrustrationEngine(db)
        self.truth = MemoryTruthEngine(db)
        self.promises = PromiseLedgerService(db)
        self.dna = ResolutionDNAManager(db, self.memory_client)

    def get_twin(self, actor: AuthenticatedActor, customer_id: str) -> dict[str, Any]:
        if actor.role != "admin" and actor.customer_id != customer_id:
            raise AuthorizationError("You do not have access to this customer's Digital Twin")
        profile = self.customers.get_by_id(customer_id)
        if not profile:
            raise NotFoundError("Customer profile not found")

        prefs = json.loads(profile.get("preferences_json") or "{}")
        constraints = json.loads(profile.get("constraints_json") or "[]")
        environment = prefs.get("environment") if isinstance(prefs.get("environment"), dict) else {}

        # Sync current environment into Truth Engine if empty
        existing_facts = self.truth.list_facts(customer_id)
        if not existing_facts and environment:
            for k, v in environment.items():
                self.truth.record_fact(
                    customer_id=customer_id,
                    subject_key=f"environment.{k}",
                    fact_text=f"{k}: {v}",
                    truth_status="customer_reported",
                    source="customer_profile",
                    confidence=0.85,
                )
            existing_facts = self.truth.list_facts(customer_id)

        dna_dash = self.dna.get_dashboard(customer_id=customer_id, include_reflection=False)
        promises = self.promises.list_promises(actor, customer_id=customer_id)
        effort_metrics = self.effort.evaluate_customer(customer_id)
        convs, _ = self.conversations.list_for_customer(customer_id=customer_id, limit=15, offset=0)

        return {
            "customer": {
                "customer_id": profile["id"],
                "full_name": profile["full_name"],
                "email": profile["email"],
                "bank_id": profile["bank_id"],
                "tier": profile["tier"],
                "created_at": profile["created_at"],
                "updated_at": profile["updated_at"],
            },
            "environment": environment,
            "preferences": {k: v for k, v in prefs.items() if k not in {"environment", "frustration_signals"}},
            "constraints": constraints,
            "effort_shield": effort_metrics,
            "truth_records": existing_facts,
            "pending_promises": [p for p in promises if p["status"] in {"PENDING", "IN_PROGRESS", "OVERDUE"}],
            "all_promises": promises,
            "resolution_dna": dna_dash.model_dump(),
            "recent_conversations": convs,
        }

    def update_twin_fact(
        self,
        actor: AuthenticatedActor,
        *,
        customer_id: str,
        subject_key: str,
        fact_text: str,
        fact_id: str | None = None,
    ) -> dict[str, Any]:
        if actor.role != "admin" and actor.customer_id != customer_id:
            raise AuthorizationError("Cannot edit another customer's Digital Twin")
        profile = self.customers.get_by_id(customer_id)
        if not profile:
            raise NotFoundError("Customer profile not found")

        updated_fact = self.truth.correct_fact(
            customer_id=customer_id,
            fact_id=fact_id,
            subject_key=subject_key,
            new_fact_text=fact_text,
            actor_label=actor.full_name,
        )
        # If updating an environment key (e.g., environment.os -> Windows 11), sync profile preferences cleanly
        if subject_key.startswith("environment."):
            env_key = subject_key.split(".", 1)[1]
            prefs = json.loads(profile.get("preferences_json") or "{}")
            env = prefs.get("environment") if isinstance(prefs.get("environment"), dict) else {}
            env[env_key] = fact_text.split(":", 1)[-1].strip() if ":" in fact_text else fact_text.strip()
            prefs["environment"] = env
            self.customers.update_preferences(customer_id=customer_id, preferences=prefs)

        return updated_fact
