"""AI Intelligence Center endpoints (model status, Hindsight status, telemetry, and execution diagnostics)."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Query

from app.api.deps import get_database, get_hindsight_client, require_admin
from app.core.config import Settings, get_settings
from app.core.security import AuthenticatedActor
from app.database.connection import DatabaseManager
from app.memory.memory import HindsightMemoryClient
from app.services.analytics_service import AnalyticsService

router = APIRouter(prefix="/api/intelligence", tags=["AI Intelligence"])


@router.get("/overview")
async def get_intelligence_overview(
    _: AuthenticatedActor = Depends(require_admin),
    db: DatabaseManager = Depends(get_database),
    memory_client: HindsightMemoryClient = Depends(get_hindsight_client),
    settings: Settings = Depends(get_settings),
) -> dict:
    hindsight_health = await memory_client.ahealth_check()
    return AnalyticsService(db, settings=settings).get_intelligence_center_data(
        hindsight_health=hindsight_health
    )


@router.get("/execution-diagnostics")
def get_recent_execution_diagnostics(
    customer_id: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    _: AuthenticatedActor = Depends(require_admin),
    db: DatabaseManager = Depends(get_database),
) -> dict:
    """Admin-only structured execution diagnostics trace across recent AI responses."""
    if customer_id:
        rows = db.fetch_all(
            """
            SELECT m.id, m.conversation_id, m.customer_id, m.created_at, m.metadata_json, cp.full_name AS customer_name
            FROM messages m
            JOIN customer_profiles cp ON cp.id = m.customer_id
            WHERE m.sender_type = 'ai' AND m.customer_id = ?
            ORDER BY m.created_at DESC
            LIMIT ?
            """,
            (customer_id, limit),
        )
    else:
        rows = db.fetch_all(
            """
            SELECT m.id, m.conversation_id, m.customer_id, m.created_at, m.metadata_json, cp.full_name AS customer_name
            FROM messages m
            JOIN customer_profiles cp ON cp.id = m.customer_id
            WHERE m.sender_type = 'ai'
            ORDER BY m.created_at DESC
            LIMIT ?
            """,
            (limit,),
        )
    traces = []
    for r in rows:
        try:
            meta = json.loads(r.get("metadata_json") or "{}")
        except Exception:
            meta = {}
        diag = meta.get("execution_diagnostics")
        if diag:
            traces.append(
                {
                    "message_id": r["id"],
                    "conversation_id": r["conversation_id"],
                    "customer_id": r["customer_id"],
                    "customer_name": r.get("customer_name"),
                    "created_at": r["created_at"],
                    "diagnostics": diag,
                }
            )
    return {"items": traces}
