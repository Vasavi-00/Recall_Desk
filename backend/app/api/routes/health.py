"""Health check endpoint verifying database, Hindsight, and Groq configuration."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_database, get_hindsight_client
from app.core.config import Settings, get_settings
from app.database.connection import DatabaseManager
from app.memory.memory import HindsightMemoryClient

router = APIRouter(prefix="/api/health", tags=["Health"])


@router.get("")
async def health_check(
    db: DatabaseManager = Depends(get_database),
    memory_client: HindsightMemoryClient = Depends(get_hindsight_client),
    settings: Settings = Depends(get_settings),
) -> dict:
    db_status = db.health_check()
    hindsight_status = await memory_client.ahealth_check()
    groq_status = {
        "status": "configured" if settings.groq_api_key else "unconfigured",
        "available": bool(settings.groq_api_key),
        "model": settings.groq_model,
    }
    overall_ok = db_status.get("available", False) and groq_status["available"]
    if not db_status.get("available", False):
        top_status = "unavailable"
    elif overall_ok and hindsight_status.get("available"):
        top_status = "healthy"
    else:
        top_status = "degraded"
    return {
        "status": top_status,
        "app": settings.app_name,
        "version": settings.app_version,
        "components": {
            "database": db_status,
            "hindsight": hindsight_status,
            "groq": groq_status,
        },
    }
