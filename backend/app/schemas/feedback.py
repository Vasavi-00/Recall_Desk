"""Feedback request and response schemas."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field


FeedbackOutcomeInput = Literal[
    "not_tried",
    "attempted",
    "failed",
    "partially_successful",
    "temporarily_successful",
    "successful",
    "needs_more_help",
]


class FeedbackSubmitRequest(BaseModel):
    recommendation_id: str = Field(min_length=3, max_length=100)
    outcome: FeedbackOutcomeInput
    customer_statement: Optional[str] = Field(default=None, max_length=1500)
    idempotency_key: Optional[str] = Field(default=None, max_length=120)


class FeedbackSubmitResponse(BaseModel):
    feedback_id: str
    recommendation_id: str
    issue_id: str
    conversation_id: str
    outcome: FeedbackOutcomeInput
    issue_status: str
    conversation_status: str
    memory_persisted: bool
    duplicate_ignored: bool = False
    message: str
