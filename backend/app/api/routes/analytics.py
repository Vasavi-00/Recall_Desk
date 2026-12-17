"""Overview and admin-only analytics and business intelligence endpoints."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query

from app.api.deps import get_current_actor, get_database, require_admin
from app.core.security import AuthenticatedActor
from app.database.connection import DatabaseManager
from app.intelligence.collective_radar import CollectiveAndRadarService
from app.intelligence.effort_shield import EffortAndFrustrationEngine
from app.intelligence.promise_ledger import PromiseLedgerService
from app.schemas.analytics import AnalyticsIssuesResponse, AnalyticsOverviewResponse
from app.services.analytics_service import AnalyticsService

router = APIRouter(prefix="/api/analytics", tags=["Analytics"])


@router.get("/overview", response_model=AnalyticsOverviewResponse)
def get_analytics_overview(
    days: Optional[int] = Query(default=None, ge=1, le=365),
    start_date: Optional[str] = Query(default=None, max_length=40),
    end_date: Optional[str] = Query(default=None, max_length=40),
    _: AuthenticatedActor = Depends(require_admin),
    db: DatabaseManager = Depends(get_database),
) -> AnalyticsOverviewResponse:
    return AnalyticsService(db).get_overview(days=days, start_date=start_date, end_date=end_date)


@router.get("/issues", response_model=AnalyticsIssuesResponse)
def get_analytics_issues(
    days: Optional[int] = Query(default=None, ge=1, le=365),
    start_date: Optional[str] = Query(default=None, max_length=40),
    end_date: Optional[str] = Query(default=None, max_length=40),
    _: AuthenticatedActor = Depends(require_admin),
    db: DatabaseManager = Depends(get_database),
) -> AnalyticsIssuesResponse:
    return AnalyticsService(db).get_issue_breakdown(days=days, start_date=start_date, end_date=end_date)


@router.get("/workspace-overview")
def get_workspace_overview(
    days: Optional[int] = Query(default=30, ge=1, le=365),
    actor: AuthenticatedActor = Depends(get_current_actor),
    db: DatabaseManager = Depends(get_database),
) -> dict:
    """Role-scoped overview for any authenticated user (full workspace for admin; self-scoped for customer)."""
    scope_customer = None if actor.role == "admin" else actor.customer_id
    svc = AnalyticsService(db)
    promises_svc = PromiseLedgerService(db)
    promises_svc.refresh_overdue(scope_customer)

    if scope_customer:
        pending_promises = int((db.fetch_one("SELECT COUNT(*) AS c FROM promises WHERE customer_id = ? AND status IN ('PENDING','IN_PROGRESS')", (scope_customer,)) or {}).get("c", 0))
        overdue_promises = int((db.fetch_one("SELECT COUNT(*) AS c FROM promises WHERE customer_id = ? AND status = 'OVERDUE'", (scope_customer,)) or {}).get("c", 0))
        open_escalations = int((db.fetch_one("SELECT COUNT(*) AS c FROM escalations WHERE customer_id = ? AND status != 'RESOLVED'", (scope_customer,)) or {}).get("c", 0))
        connected_escalations = int((db.fetch_one("SELECT COUNT(*) AS c FROM escalations WHERE customer_id = ? AND status = 'AGENT_CONNECTED'", (scope_customer,)) or {}).get("c", 0))
        effort = EffortAndFrustrationEngine(db).evaluate_customer(scope_customer)
        radar_alerts: list = []
    else:
        pending_promises = int((db.fetch_one("SELECT COUNT(*) AS c FROM promises WHERE status IN ('PENDING','IN_PROGRESS')") or {}).get("c", 0))
        overdue_promises = int((db.fetch_one("SELECT COUNT(*) AS c FROM promises WHERE status = 'OVERDUE'") or {}).get("c", 0))
        open_escalations = int((db.fetch_one("SELECT COUNT(*) AS c FROM escalations WHERE status != 'RESOLVED'") or {}).get("c", 0))
        connected_escalations = int((db.fetch_one("SELECT COUNT(*) AS c FROM escalations WHERE status = 'AGENT_CONNECTED'") or {}).get("c", 0))
        effort = None
        radar_alerts = CollectiveAndRadarService(db).get_proactive_radar()["alerts"]

    ov_model = svc.get_overview(customer_id=scope_customer, days=days)
    radar_count = len(radar_alerts)
    high_sev_count = sum(1 for a in radar_alerts if a.get("severity") in {"high", "critical"})
    effort_summary = dict(effort) if isinstance(effort, dict) else {}
    effort_summary.setdefault("blocked_failed_steps_total", ov_model.repeated_failed_recommendations_prevented)

    return {
        "overview": ov_model.model_dump(),
        "issues": svc.get_issue_breakdown(customer_id=scope_customer, days=days).model_dump(),
        "intelligence_summary": {
            "pending_promises": pending_promises,
            "overdue_promises": overdue_promises,
            "open_escalations": open_escalations,
            "connected_escalations": connected_escalations,
            "radar_alerts": radar_count,
            "promises": {"pending": pending_promises, "overdue": overdue_promises},
            "escalations": {"open": open_escalations, "connected": connected_escalations},
            "radar": {"active_alerts": radar_count, "high_severity": high_sev_count},
            "effort_shield": effort_summary,
        },
    }
