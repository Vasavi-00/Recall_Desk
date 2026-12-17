"""Explicit customer feedback endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import enforce_rate_limit, get_current_actor, get_database, get_hindsight_client
from app.core.security import AuthenticatedActor
from app.database.connection import DatabaseManager
from app.memory.memory import HindsightMemoryClient
from app.schemas.feedback import FeedbackSubmitRequest, FeedbackSubmitResponse
from app.services.feedback_service import FeedbackService

router = APIRouter(prefix="/api/chat", tags=["Feedback"])


@router.post("/feedback", response_model=FeedbackSubmitResponse)
async def submit_feedback(
    payload: FeedbackSubmitRequest,
    _: None = Depends(enforce_rate_limit),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
    memory_client: HindsightMemoryClient = Depends(get_hindsight_client),
) -> FeedbackSubmitResponse:
    service = FeedbackService(db, memory_client=memory_client)
    return await service.asubmit_feedback(actor, payload)
