"""REST APIs for Digital Twin, Truth Engine, Promise Ledger, Escalations, Simulator, Replay, Collective Intelligence, Radar & Knowledge Base."""

from __future__ import annotations

import json
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.api.deps import get_current_actor, get_database, get_hindsight_client, require_admin
from app.core.exceptions import AuthorizationError, ValidationError
from app.core.security import AuthenticatedActor
from app.database.connection import DatabaseManager, utcnow_iso
from app.database.repositories import new_id
from app.intelligence.collective_radar import CollectiveAndRadarService
from app.intelligence.digital_twin import CustomerDigitalTwinService
from app.intelligence.handoff_dna import HandoffDNAService
from app.intelligence.promise_ledger import PromiseLedgerService, PromiseStatus
from app.intelligence.simulator_replay import SimulatorAndReplayService
from app.memory.memory import HindsightMemoryClient

router = APIRouter(prefix="/api", tags=["Support Intelligence"])


class TwinFactCorrectionRequest(BaseModel):
    subject_key: str = Field(min_length=2, max_length=80)
    fact_text: str = Field(min_length=2, max_length=400)
    fact_id: Optional[str] = None


class PromiseCreateRequest(BaseModel):
    customer_id: Optional[str] = None
    promise_text: str = Field(min_length=3, max_length=400)
    responsible_team: str = Field(default="Customer Support", max_length=80)
    responsible_owner: Optional[str] = Field(default=None, max_length=80)
    conversation_id: Optional[str] = None
    issue_id: Optional[str] = None
    due_at: Optional[str] = None
    confirmed: bool = True


class PromiseUpdateRequest(BaseModel):
    status: PromiseStatus
    fulfillment_evidence: Optional[str] = Field(default=None, max_length=500)


class EscalationCreateRequest(BaseModel):
    conversation_id: str = Field(min_length=3, max_length=100)
    reason: str = Field(default="Customer requested human support", max_length=500)
    priority: Optional[Literal["normal", "high", "urgent"]] = None


class EscalationUpdateRequest(BaseModel):
    status: Literal["OPEN", "AGENT_CONNECTED", "IN_PROGRESS", "RESOLVED"]
    agent_name: Optional[str] = Field(default=None, max_length=80)


class KnowledgeCreateRequest(BaseModel):
    title: str = Field(min_length=3, max_length=160)
    category: str = Field(default="general_inquiry", max_length=60)
    product_version: Optional[str] = Field(default="All", max_length=60)
    summary: str = Field(min_length=5, max_length=500)
    steps: list[str] = Field(default_factory=list)
    symptom_keywords: list[str] = Field(default_factory=list)


# --- Customer Digital Twin & Truth Engine ---
@router.get("/twin/me")
def get_my_digital_twin(
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
    memory_client: HindsightMemoryClient = Depends(get_hindsight_client),
) -> dict:
    if not actor.customer_id:
        raise AuthorizationError("Customer profile required")
    return CustomerDigitalTwinService(db, memory_client=memory_client).get_twin(actor, actor.customer_id)


@router.get("/twin/customers/{customer_id}")
def get_customer_digital_twin(
    customer_id: str,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
    memory_client: HindsightMemoryClient = Depends(get_hindsight_client),
) -> dict:
    return CustomerDigitalTwinService(db, memory_client=memory_client).get_twin(actor, customer_id)


@router.patch("/twin/customers/{customer_id}/facts")
def correct_customer_twin_fact(
    customer_id: str,
    payload: TwinFactCorrectionRequest,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
    memory_client: HindsightMemoryClient = Depends(get_hindsight_client),
) -> dict:
    return CustomerDigitalTwinService(db, memory_client=memory_client).update_twin_fact(
        actor,
        customer_id=customer_id,
        subject_key=payload.subject_key,
        fact_text=payload.fact_text,
        fact_id=payload.fact_id,
    )


# --- Promise Ledger ---
@router.get("/promises")
def list_promises(
    customer_id: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
) -> dict:
    items = PromiseLedgerService(db).list_promises(actor, customer_id=customer_id, status=status)
    return {"items": items}


@router.post("/promises")
def create_promise(
    payload: PromiseCreateRequest,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
) -> dict:
    target_cid = payload.customer_id or actor.customer_id
    if not target_cid:
        raise ValidationError("customer_id is required")
    return PromiseLedgerService(db).create_promise(
        actor,
        customer_id=target_cid,
        promise_text=payload.promise_text,
        responsible_team=payload.responsible_team,
        responsible_owner=payload.responsible_owner,
        conversation_id=payload.conversation_id,
        issue_id=payload.issue_id,
        due_at=payload.due_at,
        confirmed=payload.confirmed,
    )


@router.patch("/promises/{promise_id}")
def update_promise(
    promise_id: str,
    payload: PromiseUpdateRequest,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
) -> dict:
    return PromiseLedgerService(db).update_promise(
        actor,
        promise_id=promise_id,
        status=payload.status,
        fulfillment_evidence=payload.fulfillment_evidence,
    )


# --- Human Handoff & Escalations ---
@router.get("/escalations")
def list_escalations(
    customer_id: Optional[str] = Query(default=None),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
) -> dict:
    return {"items": HandoffDNAService(db).list_escalations(actor, customer_id=customer_id)}


@router.post("/escalations")
def create_escalation(
    payload: EscalationCreateRequest,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
) -> dict:
    return HandoffDNAService(db).create_escalation(
        actor,
        conversation_id=payload.conversation_id,
        reason=payload.reason,
        priority=payload.priority,
    )


@router.patch("/escalations/{escalation_id}")
def update_escalation(
    escalation_id: str,
    payload: EscalationUpdateRequest,
    actor: AuthenticatedActor = Depends(require_admin),
    db: DatabaseManager = Depends(get_database),
) -> dict:
    return HandoffDNAService(db).update_escalation(
        actor,
        escalation_id=escalation_id,
        status=payload.status,
        agent_name=payload.agent_name,
    )


# --- Resolution Replay & What-If Simulator ---
@router.get("/replay/me")
def get_my_replay(
    issue_id: Optional[str] = Query(default=None),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
) -> dict:
    if not actor.customer_id:
        raise AuthorizationError("Customer profile required")
    return SimulatorAndReplayService(db).get_resolution_replay(
        actor, customer_id=actor.customer_id, issue_id=issue_id
    )


@router.get("/replay/customers/{customer_id}")
def get_customer_replay(
    customer_id: str,
    issue_id: Optional[str] = Query(default=None),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
) -> dict:
    return SimulatorAndReplayService(db).get_resolution_replay(
        actor, customer_id=customer_id, issue_id=issue_id
    )


@router.get("/simulator/evaluate")
def simulate_next_actions(
    customer_id: Optional[str] = Query(default=None),
    issue_text: Optional[str] = Query(default=None, max_length=400),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
) -> dict:
    target_cid = customer_id or actor.customer_id
    if not target_cid:
        raise ValidationError("customer_id is required")
    return SimulatorAndReplayService(db).simulate_actions(
        actor, customer_id=target_cid, issue_text=issue_text
    )


# --- Collective Intelligence & Proactive Problem Radar (Admin-only) ---
@router.get("/collective-intelligence")
def get_collective_intelligence(
    _: AuthenticatedActor = Depends(require_admin),
    db: DatabaseManager = Depends(get_database),
) -> dict:
    return CollectiveAndRadarService(db).get_collective_intelligence()


@router.get("/radar")
def get_proactive_radar(
    _: AuthenticatedActor = Depends(require_admin),
    db: DatabaseManager = Depends(get_database),
) -> dict:
    return CollectiveAndRadarService(db).get_proactive_radar()


# --- Knowledge Base ---
@router.get("/knowledge")
def list_knowledge_articles(
    q: Optional[str] = Query(default=None, max_length=120),
    category: Optional[str] = Query(default=None, max_length=60),
    _: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
) -> dict:
    clauses: list[str] = []
    params: list = []
    if category and category != "all":
        clauses.append("category = ?")
        params.append(category)
    if q and q.strip():
        like = f"%{q.strip()}%"
        clauses.append("(title LIKE ? OR summary LIKE ? OR symptom_keywords_json LIKE ?)")
        params.extend([like, like, like])
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = db.fetch_all(
        f"SELECT * FROM knowledge_articles {where} ORDER BY updated_at DESC",
        tuple(params),
    )
    items = []
    for r in rows:
        item = dict(r)
        item["steps"] = json.loads(r.get("steps_json") or "[]")
        item["symptom_keywords"] = json.loads(r.get("symptom_keywords_json") or "[]")
        item.pop("steps_json", None)
        item.pop("symptom_keywords_json", None)
        items.append(item)
    return {"items": items}


@router.post("/knowledge")
def create_knowledge_article(
    payload: KnowledgeCreateRequest,
    _: AuthenticatedActor = Depends(require_admin),
    db: DatabaseManager = Depends(get_database),
) -> dict:
    kb_id = new_id("kb")
    now = utcnow_iso()
    db.execute(
        """
        INSERT INTO knowledge_articles
            (id, title, category, product_version, symptom_keywords_json, steps_json, summary, verified_count, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
        """,
        (
            kb_id,
            payload.title.strip(),
            payload.category.strip(),
            (payload.product_version or "All").strip(),
            json.dumps(payload.symptom_keywords),
            json.dumps(payload.steps),
            payload.summary.strip(),
            now,
            now,
        ),
    )
    row = db.fetch_one("SELECT * FROM knowledge_articles WHERE id = ?", (kb_id,))
    out = dict(row or {})
    out["steps"] = payload.steps
    out["symptom_keywords"] = payload.symptom_keywords
    out.pop("steps_json", None)
    out.pop("symptom_keywords_json", None)
    return out
