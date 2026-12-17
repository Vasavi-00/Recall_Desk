"""Customer support chat endpoints (standard JSON and live SSE streaming)."""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.agents.agent import SupportAgent
from app.api.deps import enforce_rate_limit, get_agent, get_current_actor, get_database
from app.core.logging import get_logger, redact_secrets
from app.core.security import AuthenticatedActor
from app.database.connection import DatabaseManager
from app.schemas.chat import ChatMessageRequest, ChatMessageResponse
from app.services.conversation_service import ConversationService

logger = get_logger("recalldesk.api.chat")

router = APIRouter(prefix="/api/chat", tags=["Support Chat"])


@router.post("/message", response_model=ChatMessageResponse)
async def send_chat_message(
    payload: ChatMessageRequest,
    _: None = Depends(enforce_rate_limit),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
    agent: SupportAgent = Depends(get_agent),
) -> ChatMessageResponse:
    service = ConversationService(db, agent=agent)
    return await service.ahandle_message(actor, payload)


@router.post("/message/stream")
async def stream_chat_message(
    payload: ChatMessageRequest,
    _: None = Depends(enforce_rate_limit),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
    agent: SupportAgent = Depends(get_agent),
) -> StreamingResponse:
    service = ConversationService(db, agent=agent)

    async def event_generator():
        try:
            async for event in service.ahandle_message_stream(actor, payload):
                yield f"data: {json.dumps(event)}\n\n"
        except asyncio.CancelledError:
            logger.info("Client disconnected during chat stream")
            return
        except Exception as exc:
            safe_err = redact_secrets(str(exc))
            logger.error("Chat stream failed", extra={"extra_fields": {"error": safe_err}})
            yield f"data: {json.dumps({'type': 'error', 'detail': safe_err})}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
