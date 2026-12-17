"""Customer management, profile, memory explorer, timeline, and data deletion service."""

from __future__ import annotations

import json
import re
from typing import Any

from app.core.exceptions import AuthorizationError, DuplicateError, NotFoundError, ValidationError
from app.core.security import AuthenticatedActor, hash_password
from app.database.connection import DatabaseManager
from app.database.repositories import (
    AuditRepository,
    ConversationRepository,
    CustomerRepository,
    IssueAndFeedbackRepository,
    UserRepository,
    new_id,
)
from app.memory.memory import HindsightMemoryClient, get_customer_bank_id, get_memory_client
from app.memory.models import ReflectionSummary, RetrievedMemoryContext
from app.memory.reflection import MemoryReflectionService
from app.memory.retrieval import MemoryRetrievalService
from app.schemas.customer import (
    CreateCustomerRequest,
    CustomerListResponse,
    CustomerMemoryPanelResponse,
    CustomerProfileResponse,
    CustomerSummaryItem,
    MemoryTimelineEntry,
    UpdateCustomerRequest,
    UpdatePreferencesRequest,
)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class CustomerService:
    def __init__(self, db: DatabaseManager, memory_client: HindsightMemoryClient | None = None):
        self.db = db
        self.memory_client = memory_client or get_memory_client()
        self.retrieval = MemoryRetrievalService(self.memory_client)
        self.reflection = MemoryReflectionService(self.memory_client)
        self.users = UserRepository(db)
        self.customers = CustomerRepository(db)
        self.conversations = ConversationRepository(db)
        self.issues = IssueAndFeedbackRepository(db)
        self.audit = AuditRepository(db)

    def _authorize_customer_access(self, actor: AuthenticatedActor, customer_id: str) -> dict[str, Any]:
        if actor.role != "admin" and actor.customer_id != customer_id:
            raise AuthorizationError("You do not have access to this customer's records")
        profile = self.customers.get_by_id(customer_id)
        if profile is None:
            raise NotFoundError("Customer profile not found")
        return profile

    def _get_customer_profile(self, actor: AuthenticatedActor) -> dict[str, Any]:
        if not actor.customer_id:
            raise AuthorizationError("No customer profile associated with this account")
        profile = self.customers.get_by_id(actor.customer_id)
        if profile is None:
            raise NotFoundError("Customer profile not found")
        return profile

    def list_customers(
        self,
        actor: AuthenticatedActor,
        *,
        search: str | None = None,
        status: str = "active",
        limit: int = 50,
        offset: int = 0,
    ) -> CustomerListResponse:
        if actor.role != "admin":
            raise AuthorizationError("Administrator access required")
        rows, total = self.customers.list_customers(
            search=search,
            status=status,
            limit=max(1, min(100, limit)),
            offset=max(0, offset),
        )
        items = [
            CustomerSummaryItem(
                customer_id=r["id"],
                full_name=r["full_name"],
                email=r["email"],
                bank_id=r["bank_id"],
                tier=r["tier"],
                is_archived=bool(r.get("is_archived", 0)),
                conversation_count=int(r.get("conversation_count", 0) or 0),
                issue_count=int(r.get("issue_count", 0) or 0),
                unresolved_count=int(r.get("unresolved_count", 0) or 0),
                last_interaction_at=r.get("last_interaction_at"),
                created_at=r["created_at"],
            )
            for r in rows
        ]
        return CustomerListResponse(items=items, total=total, limit=limit, offset=offset)

    def create_customer(self, actor: AuthenticatedActor, payload: CreateCustomerRequest) -> CustomerProfileResponse:
        if actor.role != "admin":
            raise AuthorizationError("Administrator access required")
        email = payload.email.strip().lower()
        if not _EMAIL_RE.match(email):
            raise ValidationError("Please enter a valid email address")
        if self.users.get_by_email(email) is not None:
            raise DuplicateError("A user with this email already exists")

        full_name = payload.full_name.strip()
        user_id = new_id("usr")
        customer_id = new_id("cust")
        base_bank = get_customer_bank_id(full_name)
        bank_id = base_bank if self.customers.get_by_bank_id(base_bank) is None else f"{base_bank}-{customer_id.split('_')[-1][:6]}"

        self.users.create_user(
            user_id=user_id,
            email=email,
            password_hash=hash_password(payload.password),
            full_name=full_name,
            role="customer",
        )
        self.customers.create_profile(
            customer_id=customer_id,
            user_id=user_id,
            full_name=full_name,
            email=email,
            bank_id=bank_id,
            tier=payload.tier,
            preferences=payload.preferences,
            constraints=payload.constraints,
        )
        self.audit.log_event(
            event_type="customer.created",
            resource_type="customer_profile",
            resource_id=customer_id,
            actor_user_id=actor.user_id,
            customer_id=customer_id,
        )
        return self.get_profile_by_id(actor, customer_id)

    def get_profile_by_id(self, actor: AuthenticatedActor, customer_id: str) -> CustomerProfileResponse:
        profile = self._authorize_customer_access(actor, customer_id)
        issues = self.issues.list_issues_for_customer(profile["id"])
        verified = self.issues.list_verified_outcomes_for_customer(profile["id"])
        convs, _ = self.conversations.list_for_customer(customer_id=profile["id"], limit=20, offset=0)
        return CustomerProfileResponse(
            customer_id=profile["id"],
            user_id=profile["user_id"],
            full_name=profile["full_name"],
            email=profile["email"],
            bank_id=profile["bank_id"],
            tier=profile["tier"],
            is_archived=bool(profile.get("is_archived", 0)),
            preferences=json.loads(profile["preferences_json"] or "{}"),
            constraints=json.loads(profile["constraints_json"] or "[]"),
            issues=issues,
            conversations=convs,
            verified_outcomes=verified,
            created_at=profile["created_at"],
        )

    def get_my_profile(self, actor: AuthenticatedActor) -> CustomerProfileResponse:
        profile = self._get_customer_profile(actor)
        return self.get_profile_by_id(actor, profile["id"])

    def update_customer_by_id(
        self,
        actor: AuthenticatedActor,
        customer_id: str,
        payload: UpdateCustomerRequest,
    ) -> CustomerProfileResponse:
        self._authorize_customer_access(actor, customer_id)
        self.customers.update_profile(
            customer_id=customer_id,
            full_name=payload.full_name,
            tier=payload.tier if actor.role == "admin" else None,
            preferences=payload.preferences,
            constraints=payload.constraints,
        )
        self.audit.log_event(
            event_type="customer.updated",
            resource_type="customer_profile",
            resource_id=customer_id,
            actor_user_id=actor.user_id,
            customer_id=customer_id,
        )
        return self.get_profile_by_id(actor, customer_id)

    def set_customer_archived(
        self,
        actor: AuthenticatedActor,
        customer_id: str,
        archived: bool,
    ) -> CustomerProfileResponse:
        if actor.role != "admin":
            raise AuthorizationError("Administrator access required")
        profile = self.customers.get_by_id(customer_id)
        if profile is None:
            raise NotFoundError("Customer not found")
        self.customers.set_archived(customer_id, archived)
        self.audit.log_event(
            event_type="customer.archived" if archived else "customer.unarchived",
            resource_type="customer_profile",
            resource_id=customer_id,
            actor_user_id=actor.user_id,
            customer_id=customer_id,
        )
        return self.get_profile_by_id(actor, customer_id)

    def update_preferences(
        self,
        actor: AuthenticatedActor,
        payload: UpdatePreferencesRequest,
    ) -> CustomerProfileResponse:
        profile = self._get_customer_profile(actor)
        self.customers.update_preferences(
            customer_id=profile["id"],
            preferences=payload.preferences,
            constraints=payload.constraints,
        )
        self.audit.log_event(
            event_type="customer.preferences_updated",
            resource_type="customer_profile",
            resource_id=profile["id"],
            actor_user_id=actor.user_id,
            customer_id=profile["id"],
        )
        return self.get_my_profile(actor)

    def delete_my_history(self, actor: AuthenticatedActor) -> dict[str, Any]:
        profile = self._get_customer_profile(actor)
        deleted = self.customers.delete_customer_history(profile["id"])
        self.audit.log_event(
            event_type="customer.history_deleted",
            resource_type="customer_profile",
            resource_id=profile["id"],
            actor_user_id=actor.user_id,
            customer_id=profile["id"],
            detail=deleted,
        )
        return {"deleted": True, "counts": deleted}

    def _assemble_memory_panel(
        self,
        *,
        profile: dict[str, Any],
        ctx: RetrievedMemoryContext,
        reflection_summary: ReflectionSummary | None,
    ) -> CustomerMemoryPanelResponse:
        customer_id = profile["id"]
        customer_name = profile["full_name"]
        bank_id = profile["bank_id"]

        issues = self.issues.list_issues_for_customer(customer_id)
        verified_outcomes = self.issues.list_verified_outcomes_for_customer(customer_id)
        recs = self.db.fetch_all(
            "SELECT * FROM recommendations WHERE customer_id = ? ORDER BY created_at DESC LIMIT 40",
            (customer_id,),
        )

        confirmed_failures: list[dict[str, Any]] = []
        confirmed_successes: list[dict[str, Any]] = []
        confirmed_attempts: list[dict[str, Any]] = []
        interaction_summaries: list[dict[str, Any]] = []
        timeline: list[MemoryTimelineEntry] = []
        seen_keys: set[tuple[str, str]] = set()

        for iss in issues:
            timeline.append(
                MemoryTimelineEntry(
                    id=f"tl_iss_{iss['id']}",
                    timestamp=iss["created_at"],
                    category="customer_issue",
                    outcome_status="unresolved" if iss["status"] != "resolved" else "resolved",
                    evidence_source="customer_statement",
                    confirmed=True,
                    title=f"Reported issue: {iss['title']}",
                    detail=f"Category: {iss['category']} • Status: {iss['status']}",
                    customer_id=customer_id,
                    customer_name=customer_name,
                    bank_id=bank_id,
                )
            )

        for r in recs:
            timeline.append(
                MemoryTimelineEntry(
                    id=f"tl_rec_{r['id']}",
                    timestamp=r["created_at"],
                    category="troubleshooting_suggestion",
                    outcome_status="ai_suggested",
                    evidence_source="ai_agent",
                    confirmed=False,
                    title=f"AI suggested: {r['recommended_action']}",
                    detail=r["reason"],
                    customer_id=customer_id,
                    customer_name=customer_name,
                    bank_id=bank_id,
                )
            )

        for vo in verified_outcomes:
            entry = {
                "solution": vo["solution_text"],
                "outcome": vo["outcome_status"],
                "customer_statement": vo.get("customer_statement"),
                "verified_at": vo["verified_at"],
                "source": "verified_database_outcome",
                "confirmed": True,
            }
            seen_keys.add((vo["outcome_status"], vo["solution_text"].strip().lower()))
            if vo["outcome_status"] == "failed":
                confirmed_failures.append(entry)
            elif vo["outcome_status"] == "successful":
                confirmed_successes.append(entry)
            elif vo["outcome_status"] == "attempted":
                confirmed_attempts.append(entry)

            timeline.append(
                MemoryTimelineEntry(
                    id=f"tl_vo_{vo['id']}",
                    timestamp=vo["verified_at"],
                    category=f"confirmed_{vo['outcome_status']}",
                    outcome_status=vo["outcome_status"],
                    evidence_source=vo.get("evidence_source") or "customer_feedback",
                    confirmed=True,
                    title=f"Customer confirmed {vo['outcome_status']}: {vo['solution_text']}",
                    detail=vo.get("customer_statement"),
                    customer_id=customer_id,
                    customer_name=customer_name,
                    bank_id=bank_id,
                )
            )

        for item in ctx.confirmed_failures:
            sol = item.suggested_solution or item.text.splitlines()[0]
            if ("failed", sol.strip().lower()) not in seen_keys:
                confirmed_failures.append(
                    {
                        "solution": sol,
                        "outcome": "failed",
                        "customer_statement": item.customer_statement,
                        "verified_at": item.timestamp,
                        "source": "hindsight_memory",
                        "confirmed": True,
                    }
                )
                timeline.append(
                    MemoryTimelineEntry(
                        id=f"tl_hs_{item.memory_id or len(timeline)}",
                        timestamp=item.timestamp,
                        category=item.category.value,
                        outcome_status="failed",
                        evidence_source=item.evidence_source.value,
                        confirmed=True,
                        title=f"Confirmed failed (Hindsight): {sol}",
                        detail=item.customer_statement or item.text,
                        customer_id=customer_id,
                        customer_name=customer_name,
                        bank_id=bank_id,
                    )
                )

        for item in ctx.confirmed_successes:
            sol = item.suggested_solution or item.text.splitlines()[0]
            if ("successful", sol.strip().lower()) not in seen_keys:
                confirmed_successes.append(
                    {
                        "solution": sol,
                        "outcome": "successful",
                        "customer_statement": item.customer_statement,
                        "verified_at": item.timestamp,
                        "source": "hindsight_memory",
                        "confirmed": True,
                    }
                )
                timeline.append(
                    MemoryTimelineEntry(
                        id=f"tl_hs_succ_{item.memory_id or len(timeline)}",
                        timestamp=item.timestamp,
                        category=item.category.value,
                        outcome_status="successful",
                        evidence_source=item.evidence_source.value,
                        confirmed=True,
                        title=f"Confirmed success (Hindsight): {sol}",
                        detail=item.customer_statement or item.text,
                        customer_id=customer_id,
                        customer_name=customer_name,
                        bank_id=bank_id,
                    )
                )

        for item in ctx.confirmed_attempts:
            sol = item.suggested_solution or item.text.splitlines()[0]
            if ("attempted", sol.strip().lower()) not in seen_keys:
                confirmed_attempts.append(
                    {
                        "solution": sol,
                        "outcome": "attempted",
                        "customer_statement": item.customer_statement,
                        "verified_at": item.timestamp,
                        "source": "hindsight_memory",
                        "confirmed": True,
                    }
                )

        for item in ctx.items:
            if item.category.value in {"previous_conversation", "interaction_summary"}:
                interaction_summaries.append(
                    {
                        "text": item.text,
                        "category": item.category.value,
                        "outcome_status": item.outcome_status.value,
                        "evidence_source": item.evidence_source.value,
                        "confirmed": item.is_customer_confirmed,
                        "timestamp": item.timestamp,
                    }
                )

        unconfirmed_suggestions = [
            {
                "id": r["id"],
                "solution": r["recommended_action"],
                "status": r["status"],
                "created_at": r["created_at"],
                "confirmed": False,
            }
            for r in recs
            if r["status"] in {"ai_suggested", "not_tried"}
        ]
        unresolved_problems = [
            {
                "id": i["id"],
                "title": i["title"],
                "category": i["category"],
                "status": i["status"],
                "updated_at": i["updated_at"],
            }
            for i in issues
            if i["status"] != "resolved"
        ]

        timeline.sort(key=lambda e: e.timestamp or "", reverse=True)

        return CustomerMemoryPanelResponse(
            customer_id=customer_id,
            customer_name=customer_name,
            bank_id=bank_id,
            memory_available=ctx.available,
            error_message=ctx.error_message,
            previous_issues=issues,
            confirmed_attempts=confirmed_attempts,
            confirmed_failures=confirmed_failures,
            confirmed_successes=confirmed_successes,
            unconfirmed_ai_suggestions=unconfirmed_suggestions,
            unresolved_problems=unresolved_problems,
            interaction_summaries=interaction_summaries[:15],
            timeline=timeline[:40],
            preferences=json.loads(profile["preferences_json"] or "{}"),
            constraints=json.loads(profile["constraints_json"] or "[]"),
            reflection=reflection_summary.model_dump() if reflection_summary else None,
        )

    async def aget_memory_panel_for_customer(
        self,
        actor: AuthenticatedActor,
        customer_id: str,
        *,
        include_reflection: bool = False,
    ) -> CustomerMemoryPanelResponse:
        profile = self._authorize_customer_access(actor, customer_id)
        ctx = await self.retrieval.aretrieve_context(
            bank_id=profile["bank_id"],
            customer_name=profile["full_name"],
            customer_id=profile["id"],
            query="All previous issues, confirmed solutions, failures, attempts, and preferences",
        )
        refl = None
        if include_reflection and ctx.available:
            refl = await self.reflection.areflect_customer_history(
                bank_id=profile["bank_id"],
                customer_name=profile["full_name"],
                customer_id=profile["id"],
            )
        return self._assemble_memory_panel(profile=profile, ctx=ctx, reflection_summary=refl)

    async def aget_memory_panel(
        self,
        actor: AuthenticatedActor,
        *,
        include_reflection: bool = False,
    ) -> CustomerMemoryPanelResponse:
        profile = self._get_customer_profile(actor)
        return await self.aget_memory_panel_for_customer(
            actor,
            profile["id"],
            include_reflection=include_reflection,
        )

    def get_memory_panel_sync(
        self,
        actor: AuthenticatedActor,
        *,
        include_reflection: bool = False,
        customer_id: str | None = None,
    ) -> CustomerMemoryPanelResponse:
        profile = (
            self._authorize_customer_access(actor, customer_id)
            if customer_id
            else self._get_customer_profile(actor)
        )
        ctx = self.retrieval.retrieve_context_sync(
            bank_id=profile["bank_id"],
            customer_name=profile["full_name"],
            customer_id=profile["id"],
            query="All previous issues, confirmed solutions, failures, attempts, and preferences",
        )
        refl = None
        if include_reflection and ctx.available:
            refl = self.reflection.reflect_customer_history_sync(
                bank_id=profile["bank_id"],
                customer_name=profile["full_name"],
                customer_id=profile["id"],
            )
        return self._assemble_memory_panel(profile=profile, ctx=ctx, reflection_summary=refl)
