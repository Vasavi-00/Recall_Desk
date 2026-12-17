"""Real-time SSE event stream and recent server event endpoints."""

from __future__ import annotations

import json
from typing import Optional

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import StreamingResponse

from app.api.deps import get_current_actor, get_database
from app.core.security import AuthenticatedActor
from app.database.connection import DatabaseManager
from app.realtime.event_bus import get_event_bus

router = APIRouter(prefix="/api/events", tags=["Real-Time Events"])


@router.get("/recent")
def get_recent_events(
    after_id: Optional[str] = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
) -> dict:
    bus = get_event_bus()
    live = bus.get_recent(
        customer_id=actor.customer_id,
        is_admin=(actor.role == "admin"),
        after_id=after_id,
        limit=limit,
    )
    if live:
        return {"items": live}

    # Fallback to persisted event log so reloads preserve activity timeline
    if actor.role == "admin":
        rows = db.fetch_all(
            "SELECT * FROM realtime_events_log ORDER BY created_at DESC LIMIT ?",
            (limit,),
        )
    elif actor.customer_id:
        rows = db.fetch_all(
            "SELECT * FROM realtime_events_log WHERE customer_id = ? ORDER BY created_at DESC LIMIT ?",
            (actor.customer_id, limit),
        )
    else:
        rows = []

    items = []
    for r in reversed(rows):
        try:
            data = json.loads(r.get("payload_json") or "{}")
        except Exception:
            data = {}
        items.append(
            {
                "id": r["id"],
                "type": r["event_type"],
                "customer_id": r.get("customer_id"),
                "conversation_id": r.get("conversation_id"),
                "timestamp": r["created_at"],
                "data": data,
            }
        )
    return {"items": items}


@router.get("/stream")
async def stream_realtime_events(
    last_event_id: Optional[str] = Header(default=None, alias="Last-Event-ID"),
    after_id: Optional[str] = Query(default=None),
    actor: AuthenticatedActor = Depends(get_current_actor),
) -> StreamingResponse:
    bus = get_event_bus()
    resume_from = last_event_id or after_id

    async def generator():
        async for ev in bus.subscribe(
            customer_id=actor.customer_id,
            is_admin=(actor.role == "admin"),
            after_id=resume_from,
        ):
            ev_id = ev.get("id") or ""
            prefix = f"id: {ev_id}\n" if ev_id else ""
            yield f"{prefix}event: {ev['type']}\ndata: {json.dumps(ev)}\n\n"

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
