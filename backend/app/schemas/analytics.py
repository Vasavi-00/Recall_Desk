"""Analytics, overview, intelligence, and workspace settings schemas."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class CategoryMetric(BaseModel):
    category: str
    count: int
    resolved_count: int
    unresolved_count: int


class DailyActivityPoint(BaseModel):
    date: str
    conversations: int
    issues: int
    resolved_issues: int


class SolutionOutcomeMetric(BaseModel):
    solution: str
    count: int


class RecentActivityItem(BaseModel):
    id: str
    event_type: str
    title: str
    customer_id: Optional[str] = None
    customer_name: Optional[str] = None
    timestamp: str


class AnalyticsOverviewResponse(BaseModel):
    total_customers: int
    total_conversations: int
    active_conversations: int = 0
    total_issues: int
    resolved_issues: int
    unresolved_issues: int
    issue_resolution_rate_pct: Optional[float] = None
    total_recommendations: int
    confirmed_successful_recommendations: int
    confirmed_failed_recommendations: int
    confirmed_attempted_recommendations: int
    unconfirmed_ai_suggestions: int
    recommendation_success_rate_pct: Optional[float] = None
    recommendation_failure_rate_pct: Optional[float] = None
    repeated_failed_recommendations_prevented: int
    repeat_issue_customers_count: int
    average_resolution_time_minutes: Optional[float] = None
    total_ai_messages: int
    total_tokens_used: int
    daily_activity: List[DailyActivityPoint] = Field(default_factory=list)
    top_failed_solutions: List[SolutionOutcomeMetric] = Field(default_factory=list)
    top_successful_solutions: List[SolutionOutcomeMetric] = Field(default_factory=list)
    recent_activity: List[RecentActivityItem] = Field(default_factory=list)
    metric_definitions: dict[str, str] = Field(default_factory=dict)


class UnresolvedIssueSummary(BaseModel):
    title: str
    category: str
    occurrences: int


class RepeatCustomerMetric(BaseModel):
    customer_id: str
    customer_name: str
    issue_count: int
    unresolved_count: int


class AnalyticsIssuesResponse(BaseModel):
    most_frequent_categories: List[CategoryMetric] = Field(default_factory=list)
    most_common_unresolved_issues: List[UnresolvedIssueSummary] = Field(default_factory=list)
    repeat_customers: List[RepeatCustomerMetric] = Field(default_factory=list)


class WorkspaceSettingsResponse(BaseModel):
    workspace_name: str = "RecallDesk Production"
    default_reflection_on_complex: bool = True
    memory_recall_max_tokens: int = 2048
    groq_model: str
    hindsight_base_url: str
    audit_retention_days: int
    notifications_enabled: bool = True


class UpdateWorkspaceSettingsRequest(BaseModel):
    workspace_name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    default_reflection_on_complex: Optional[bool] = None
    notifications_enabled: Optional[bool] = None
