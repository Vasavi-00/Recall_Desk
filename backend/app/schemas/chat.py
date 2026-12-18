"""Chat and conversation request/response schemas."""

from __future__ import annotations

from typing import Any, List, Optional

from pydantic import BaseModel, Field


class ChatMessageRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: Optional[str] = None
    customer_id: Optional[str] = None
    force_reflection: bool = False
    idempotency_key: Optional[str] = Field(default=None, max_length=128)


class ChatTranscribeRequest(BaseModel):
    audio_base64: str = Field(min_length=8, max_length=8_000_000)
    mime_type: str = Field(default="audio/webm", max_length=64)
    language: Optional[str] = Field(default=None, max_length=16)


class ChatTranscribeResponse(BaseModel):
    text: str
    language: str
    model: str


class RecommendationView(BaseModel):
    id: str
    conversation_id: str
    issue_id: str
    recommended_action: str
    reason: str
    blocked_failed_solutions: List[str] = Field(default_factory=list)
    confidence: str
    clarification_required: bool
    status: str
    created_at: str
    updated_at: str


class ChatMessageResponse(BaseModel):
    conversation_id: str
    issue_id: str
    message_id: str
    recommendation_id: str
    customer_message: str
    issue_category: str
    is_troubleshooting: bool = True
    relevant_history: str
    recommended_action: str
    reason_for_recommendation: str
    clarification_required: bool
    confidence: str
    blocked_failed_solutions: List[str] = Field(default_factory=list)
    prior_successful_solutions: List[str] = Field(default_factory=list)
    missing_diagnostics: List[str] = Field(default_factory=list)
    detected_constraints: List[str] = Field(default_factory=list)
    detected_preferences: List[str] = Field(default_factory=list)
    escalation_recommended: bool = False
    escalation_reason: Optional[str] = None
    memory_available: bool
    memory_stored: bool
    used_reflection: bool
    reflection_summary: Optional[dict[str, Any]] = None
    repeated_failure_warning: Optional[str] = None
    researched_sources: List[dict[str, Any]] = Field(default_factory=list)
    knowledge_sources: List[dict[str, Any]] = Field(default_factory=list)
    suggested_replies: List[str] = Field(default_factory=list)
    issue_continuity: str = "new_issue"
    sentiment: str = "neutral"
    frustration_level: str = "calm"
    frustration_signals: List[str] = Field(default_factory=list)
    customer_environment: dict[str, str] = Field(default_factory=dict)
    returning_issue_detected: bool = False
    detected_commitments: List[str] = Field(default_factory=list)
    resolution_dna: Optional[dict[str, Any]] = None
    execution_diagnostics: Optional[dict[str, Any]] = None
    token_usage: dict[str, int] = Field(default_factory=dict)
    model: str


class MessageView(BaseModel):
    id: str
    sender_type: str
    content: str
    issue_category: Optional[str] = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str


class ConversationSummaryView(BaseModel):
    id: str
    customer_id: str
    customer_name: Optional[str] = None
    customer_email: Optional[str] = None
    customer_bank_id: Optional[str] = None
    title: str
    status: str
    resolution_status: Optional[str] = None
    last_message: Optional[str] = None
    issue_category: str
    created_at: str
    updated_at: str
    closed_at: Optional[str] = None


class ConversationListResponse(BaseModel):
    items: List[ConversationSummaryView]
    total: int
    limit: int
    offset: int


class ConversationDetailResponse(BaseModel):
    conversation: ConversationSummaryView
    messages: List[MessageView]
    recommendations: List[RecommendationView]
    issue: Optional[dict[str, Any]] = None
