"""Conversation history and detail endpoints."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query

from app.api.deps import get_current_actor, get_database
from app.core.security import AuthenticatedActor
from app.database.connection import DatabaseManager
from app.schemas.chat import ConversationDetailResponse, ConversationListResponse
from app.services.conversation_service import ConversationService

router = APIRouter(prefix="/api/conversations", tags=["Conversations"])


@router.get("", response_model=ConversationListResponse)
def list_conversations(
    q: Optional[str] = Query(default=None, max_length=120),
    issue_category: Optional[str] = Query(default=None, max_length=50),
    status_filter: Optional[str] = Query(default=None, alias="status", max_length=40),
    customer_id: Optional[str] = Query(default=None, max_length=80),
    start_date: Optional[str] = Query(default=None, max_length=40),
    end_date: Optional[str] = Query(default=None, max_length=40),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
) -> ConversationListResponse:
    return ConversationService(db).list_conversations(
        actor,
        search=q,
        issue_category=issue_category,
        status=status_filter,
        customer_id=customer_id,
        start_date=start_date,
        end_date=end_date,
        limit=limit,
        offset=offset,
    )


@router.get("/{conversation_id}", response_model=ConversationDetailResponse)
def get_conversation(
    conversation_id: str,
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
) -> ConversationDetailResponse:
    return ConversationService(db).get_conversation_detail(actor, conversation_id)
