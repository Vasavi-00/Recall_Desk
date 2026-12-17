"""Customer profile, management, timeline, and memory panel schemas."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class UpdatePreferencesRequest(BaseModel):
    preferences: Dict[str, Any] = Field(default_factory=dict)
    constraints: Optional[List[str]] = None


class CreateCustomerRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=5, max_length=200)
    password: str = Field(default="RecallDemoUser1!", min_length=8, max_length=128)
    tier: str = Field(default="standard", max_length=40)
    preferences: Dict[str, Any] = Field(default_factory=dict)
    constraints: List[str] = Field(default_factory=list)


class UpdateCustomerRequest(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    tier: Optional[str] = Field(default=None, max_length=40)
    preferences: Optional[Dict[str, Any]] = None
    constraints: Optional[List[str]] = None


class ArchiveCustomerRequest(BaseModel):
    archived: bool = True


class CustomerSummaryItem(BaseModel):
    customer_id: str
    full_name: str
    email: str
    bank_id: str
    tier: str
    is_archived: bool = False
    conversation_count: int = 0
    issue_count: int = 0
    unresolved_count: int = 0
    last_interaction_at: Optional[str] = None
    created_at: str


class CustomerListResponse(BaseModel):
    items: List[CustomerSummaryItem]
    total: int
    limit: int
    offset: int


class CustomerProfileResponse(BaseModel):
    customer_id: str
    user_id: str
    full_name: str
    email: str
    bank_id: str
    tier: str
    is_archived: bool = False
    preferences: Dict[str, Any] = Field(default_factory=dict)
    constraints: List[str] = Field(default_factory=list)
    issues: List[Dict[str, Any]] = Field(default_factory=list)
    conversations: List[Dict[str, Any]] = Field(default_factory=list)
    verified_outcomes: List[Dict[str, Any]] = Field(default_factory=list)
    created_at: str


class MemoryTimelineEntry(BaseModel):
    id: str
    timestamp: Optional[str] = None
    category: str
    outcome_status: str
    evidence_source: str
    confirmed: bool
    title: str
    detail: Optional[str] = None
    customer_id: str
    customer_name: str
    bank_id: str


class CustomerMemoryPanelResponse(BaseModel):
    customer_id: str
    customer_name: Optional[str] = None
    bank_id: str
    memory_available: bool
    error_message: Optional[str] = None
    previous_issues: List[Dict[str, Any]] = Field(default_factory=list)
    confirmed_attempts: List[Dict[str, Any]] = Field(default_factory=list)
    confirmed_failures: List[Dict[str, Any]] = Field(default_factory=list)
    confirmed_successes: List[Dict[str, Any]] = Field(default_factory=list)
    unconfirmed_ai_suggestions: List[Dict[str, Any]] = Field(default_factory=list)
    unresolved_problems: List[Dict[str, Any]] = Field(default_factory=list)
    interaction_summaries: List[Dict[str, Any]] = Field(default_factory=list)
    timeline: List[MemoryTimelineEntry] = Field(default_factory=list)
    preferences: Dict[str, Any] = Field(default_factory=dict)
    constraints: List[str] = Field(default_factory=list)
    reflection: Optional[Dict[str, Any]] = None
