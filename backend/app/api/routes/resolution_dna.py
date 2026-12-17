"""Resolution DNA REST endpoints for customer & admin diagnostic intelligence."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.api.deps import get_current_actor, get_database, get_hindsight_client, require_admin
from app.core.exceptions import AuthorizationError, NotFoundError
from app.core.security import AuthenticatedActor
from app.database.connection import DatabaseManager
from app.memory.memory import HindsightMemoryClient
from app.resolution_dna.manager import ResolutionDNAManager
from app.resolution_dna.models import ResolutionDNADashboardResponse

router = APIRouter(prefix="/api/resolution-dna", tags=["Resolution DNA"])


@router.get("/me", response_model=ResolutionDNADashboardResponse)
async def get_my_resolution_dna(
    reflect: bool = Query(default=False),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
    memory_client: HindsightMemoryClient = Depends(get_hindsight_client),
) -> ResolutionDNADashboardResponse:
    if not actor.customer_id:
        raise AuthorizationError("Customer profile required to view Resolution DNA")
    mgr = ResolutionDNAManager(db, memory_client=memory_client)
    return await mgr.aget_dashboard(customer_id=actor.customer_id, include_reflection=reflect)


@router.get("/customers/{customer_id}", response_model=ResolutionDNADashboardResponse)
async def get_customer_resolution_dna(
    customer_id: str,
    reflect: bool = Query(default=False),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
    memory_client: HindsightMemoryClient = Depends(get_hindsight_client),
) -> ResolutionDNADashboardResponse:
    if actor.role != "admin" and actor.customer_id != customer_id:
        raise AuthorizationError("You do not have access to another customer's Resolution DNA")
    mgr = ResolutionDNAManager(db, memory_client=memory_client)
    try:
        return await mgr.aget_dashboard(customer_id=customer_id, include_reflection=reflect)
    except ValueError as exc:
        raise NotFoundError(str(exc)) from exc


@router.get("/metrics")
def get_resolution_dna_metrics(
    _: AuthenticatedActor = Depends(require_admin),
    db: DatabaseManager = Depends(get_database),
) -> dict:
    fp_count = int((db.fetch_one("SELECT COUNT(*) AS c FROM issue_fingerprints") or {}).get("c", 0))
    att_rows = db.fetch_all("SELECT outcome_state, COUNT(*) AS c FROM resolution_attempts GROUP BY outcome_state")
    link_rows = db.fetch_all("SELECT classification, COUNT(*) AS c FROM issue_links GROUP BY classification")
    pattern_count = int((db.fetch_one("SELECT COUNT(*) AS c FROM resolution_patterns") or {}).get("c", 0))
    relapsed = int((db.fetch_one("SELECT COUNT(*) AS c FROM resolution_attempts WHERE issue_returned = 1") or {}).get("c", 0))
    return {
        "total_fingerprints": fp_count,
        "total_patterns": pattern_count,
        "relapsed_attempts": relapsed,
        "attempts_by_outcome": {r["outcome_state"]: int(r["c"]) for r in att_rows},
        "issue_links_by_classification": {r["classification"]: int(r["c"]) for r in link_rows},
    }
