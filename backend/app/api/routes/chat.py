"""Customer support chat endpoints (standard JSON and live SSE streaming)."""

from __future__ import annotations

import asyncio
import base64
import binascii
import json

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from app.agents.agent import SupportAgent
from app.api.deps import enforce_rate_limit, get_agent, get_current_actor, get_database
from app.core.exceptions import ConfigurationError
from app.core.logging import get_logger, redact_secrets
from app.core.security import AuthenticatedActor
from app.database.connection import DatabaseManager
from app.schemas.chat import (
    ChatMessageRequest,
    ChatMessageResponse,
    ChatTranscribeRequest,
    ChatTranscribeResponse,
)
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


@router.post("/transcribe", response_model=ChatTranscribeResponse)
async def transcribe_voice_input(
    payload: ChatTranscribeRequest,
    _: None = Depends(enforce_rate_limit),
    actor: AuthenticatedActor = Depends(get_current_actor),
    agent: SupportAgent = Depends(get_agent),
) -> ChatTranscribeResponse:
    """Transcribe customer voice input (English or Telugu) via Groq Whisper."""
    raw_b64 = payload.audio_base64.split(",", 1)[-1].strip()
    try:
        audio_bytes = base64.b64decode(raw_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Invalid base64 audio payload.") from exc
    if not audio_bytes or len(audio_bytes) > 5 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Audio clip must be between 1 byte and 5 MB.")

    ext = "webm"
    mime = (payload.mime_type or "").lower()
    if "wav" in mime:
        ext = "wav"
    elif "mp4" in mime or "m4a" in mime:
        ext = "m4a"
    elif "ogg" in mime:
        ext = "ogg"
    elif "mpeg" in mime or "mp3" in mime:
        ext = "mp3"

    lang_hint = (payload.language or "").strip().lower()
    iso_lang: str | None = None
    if lang_hint.startswith("te"):
        iso_lang = "te"
    elif lang_hint.startswith("en"):
        iso_lang = "en"

    model_name = "whisper-large-v3-turbo"
    try:
        client = agent._get_async_groq()
        kwargs: dict = {
            "file": (f"voice.{ext}", audio_bytes),
            "model": model_name,
            "response_format": "json",
            "prompt": "Bilingual customer support voice query in Telugu (తెలుగు), Romanized Telugu, or English.",
        }
        if iso_lang:
            kwargs["language"] = iso_lang
        result = await asyncio.wait_for(
            client.audio.transcriptions.create(**kwargs),
            timeout=25.0,
        )
        transcript = (getattr(result, "text", None) or (result.get("text") if isinstance(result, dict) else "") or "").strip()
        return ChatTranscribeResponse(
            text=transcript,
            language=iso_lang or "auto",
            model=model_name,
        )
    except ConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        safe_err = redact_secrets(str(exc))
        logger.error("Voice transcription failed", extra={"extra_fields": {"actor": actor.customer_id, "error": safe_err}})
        raise HTTPException(status_code=502, detail=f"Voice transcription failed: {safe_err}") from exc
