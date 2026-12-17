"""Real-data business intelligence, overview, and AI intelligence center service."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from app.core.config import Settings, get_settings
from app.database.connection import DatabaseManager
from app.schemas.analytics import (
    AnalyticsIssuesResponse,
    AnalyticsOverviewResponse,
    CategoryMetric,
    DailyActivityPoint,
    RecentActivityItem,
    RepeatCustomerMetric,
    SolutionOutcomeMetric,
    UnresolvedIssueSummary,
)


def _resolve_date_bounds(
    *,
    days: int | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> tuple[str | None, str | None]:
    if start_date or end_date:
        return start_date, end_date
    if days and days > 0:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        return cutoff, None
    return None, None


class AnalyticsService:
    """Computes support quality metrics strictly from verified relational database rows."""

    def __init__(self, db: DatabaseManager, settings: Settings | None = None):
        self.db = db
        self.settings = settings or get_settings()

    def _build_where(
        self,
        *,
        alias: str = "",
        col_time: str = "created_at",
        customer_id: str | None = None,
        start_bound: str | None = None,
        end_bound: str | None = None,
    ) -> tuple[str, list[Any]]:
        prefix = f"{alias}." if alias else ""
        clauses: list[str] = []
        params: list[Any] = []
        if customer_id:
            clauses.append(f"{prefix}customer_id = ?")
            params.append(customer_id)
        if start_bound:
            clauses.append(f"{prefix}{col_time} >= ?")
            params.append(start_bound)
        if end_bound:
            clauses.append(f"{prefix}{col_time} <= ?")
            params.append(end_bound)
        return ("WHERE " + " AND ".join(clauses)) if clauses else "", params

    def get_overview(
        self,
        *,
        customer_id: str | None = None,
        days: int | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> AnalyticsOverviewResponse:
        start_bound, end_bound = _resolve_date_bounds(days=days, start_date=start_date, end_date=end_date)

        if customer_id:
            total_customers = 1
        else:
            total_customers = int(
                (self.db.fetch_one("SELECT COUNT(*) AS c FROM customer_profiles WHERE COALESCE(is_archived, 0) = 0") or {}).get("c", 0)
            )

        conv_where, conv_params = self._build_where(customer_id=customer_id, start_bound=start_bound, end_bound=end_bound)
        total_conversations = int(
            (self.db.fetch_one(f"SELECT COUNT(*) AS c FROM conversations {conv_where}", tuple(conv_params)) or {}).get("c", 0)
        )
        active_suffix = "AND status != 'resolved'" if conv_where else "WHERE status != 'resolved'"
        active_conversations = int(
            (self.db.fetch_one(f"SELECT COUNT(*) AS c FROM conversations {conv_where} {active_suffix}", tuple(conv_params)) or {}).get("c", 0)
        )

        iss_where, iss_params = self._build_where(customer_id=customer_id, start_bound=start_bound, end_bound=end_bound)
        total_issues = int(
            (self.db.fetch_one(f"SELECT COUNT(*) AS c FROM issues {iss_where}", tuple(iss_params)) or {}).get("c", 0)
        )
        res_suffix = "AND status = 'resolved'" if iss_where else "WHERE status = 'resolved'"
        resolved_issues = int(
            (self.db.fetch_one(f"SELECT COUNT(*) AS c FROM issues {iss_where} {res_suffix}", tuple(iss_params)) or {}).get("c", 0)
        )
        unresolved_issues = total_issues - resolved_issues
        resolution_rate = round((resolved_issues / total_issues) * 100, 1) if total_issues > 0 else None

        rec_where, rec_params = self._build_where(customer_id=customer_id, start_bound=start_bound, end_bound=end_bound)
        rec_counts = self.db.fetch_all(
            f"SELECT status, COUNT(*) AS c FROM recommendations {rec_where} GROUP BY status",
            tuple(rec_params),
        )
        status_map = {row["status"]: int(row["c"]) for row in rec_counts}
        total_recs = sum(status_map.values())
        confirmed_success = status_map.get("successful", 0)
        confirmed_failed = status_map.get("failed", 0)
        confirmed_attempted = status_map.get("attempted", 0)
        unconfirmed_ai = status_map.get("ai_suggested", 0) + status_map.get("not_tried", 0)

        confirmed_outcome_denom = confirmed_success + confirmed_failed
        rec_success_rate = round((confirmed_success / confirmed_outcome_denom) * 100, 1) if confirmed_outcome_denom > 0 else None
        rec_failure_rate = round((confirmed_failed / confirmed_outcome_denom) * 100, 1) if confirmed_outcome_denom > 0 else None

        prev_suffix = "AND prevented_repeat_failure = 1" if rec_where else "WHERE prevented_repeat_failure = 1"
        prevented_row = self.db.fetch_one(
            f"SELECT COUNT(*) AS c FROM recommendations {rec_where} {prev_suffix}",
            tuple(rec_params),
        )
        prevented_count = int((prevented_row or {}).get("c", 0))

        repeat_customers_row = self.db.fetch_one(
            f"SELECT COUNT(*) AS c FROM (SELECT customer_id FROM issues {iss_where} GROUP BY customer_id HAVING COUNT(*) > 1) t",
            tuple(iss_params),
        )
        repeat_customers_count = int((repeat_customers_row or {}).get("c", 0))

        resolved_rows = self.db.fetch_all(
            f"SELECT created_at, resolved_at FROM issues {iss_where} {res_suffix} AND resolved_at IS NOT NULL",
            tuple(iss_params),
        )
        durations: list[float] = []
        for row in resolved_rows:
            try:
                start = datetime.fromisoformat(row["created_at"])
                end = datetime.fromisoformat(row["resolved_at"])
                durations.append(max(0.0, (end - start).total_seconds() / 60.0))
            except Exception:
                continue
        avg_res_minutes = round(sum(durations) / len(durations), 1) if durations else None

        msg_where, msg_params = self._build_where(customer_id=customer_id, start_bound=start_bound, end_bound=end_bound)
        ai_suffix = "AND sender_type = 'ai'" if msg_where else "WHERE sender_type = 'ai'"
        ai_msgs = self.db.fetch_all(
            f"SELECT metadata_json FROM messages {msg_where} {ai_suffix}",
            tuple(msg_params),
        )
        total_tokens = 0
        for msg in ai_msgs:
            try:
                meta = json.loads(msg["metadata_json"] or "{}")
                usage = meta.get("token_usage") or {}
                total_tokens += int(usage.get("total_tokens", 0) or 0)
            except Exception:
                continue

        # Daily activity series from real timestamps
        conv_rows = self.db.fetch_all(f"SELECT created_at FROM conversations {conv_where}", tuple(conv_params))
        iss_rows = self.db.fetch_all(f"SELECT created_at, status FROM issues {iss_where}", tuple(iss_params))
        daily_map: dict[str, dict[str, int]] = defaultdict(lambda: {"conversations": 0, "issues": 0, "resolved_issues": 0})
        for r in conv_rows:
            day = str(r["created_at"])[:10]
            if day:
                daily_map[day]["conversations"] += 1
        for r in iss_rows:
            day = str(r["created_at"])[:10]
            if day:
                daily_map[day]["issues"] += 1
                if r["status"] == "resolved":
                    daily_map[day]["resolved_issues"] += 1
        daily_activity = [
            DailyActivityPoint(date=d, **daily_map[d])
            for d in sorted(daily_map.keys())[-14:]
        ]

        vo_where, vo_params = self._build_where(col_time="verified_at", customer_id=customer_id, start_bound=start_bound, end_bound=end_bound)
        fail_suffix = "AND outcome_status = 'failed'" if vo_where else "WHERE outcome_status = 'failed'"
        succ_suffix = "AND outcome_status = 'successful'" if vo_where else "WHERE outcome_status = 'successful'"

        top_failed_rows = self.db.fetch_all(
            f"SELECT solution_text, COUNT(*) AS c FROM verified_outcomes {vo_where} {fail_suffix} GROUP BY solution_text ORDER BY c DESC LIMIT 6",
            tuple(vo_params),
        )
        top_succ_rows = self.db.fetch_all(
            f"SELECT solution_text, COUNT(*) AS c FROM verified_outcomes {vo_where} {succ_suffix} GROUP BY solution_text ORDER BY c DESC LIMIT 6",
            tuple(vo_params),
        )

        # Recent activity feed
        aud_where = "WHERE a.customer_id = ?" if customer_id else ""
        aud_params = (customer_id,) if customer_id else ()
        aud_rows = self.db.fetch_all(
            f"""
            SELECT a.id, a.event_type, a.resource_type, a.customer_id, a.detail_json, a.created_at, cp.full_name AS customer_name
            FROM audit_events a
            LEFT JOIN customer_profiles cp ON cp.id = a.customer_id
            {aud_where}
            ORDER BY a.created_at DESC
            LIMIT 10
            """,
            aud_params,
        )
        recent_activity = []
        for a in aud_rows:
            detail = {}
            try:
                detail = json.loads(a["detail_json"] or "{}")
            except Exception:
                pass
            label = a["event_type"].replace(".", " • ")
            if detail.get("outcome"):
                label = f"Feedback verified: {detail['outcome']}"
            elif detail.get("issue_category"):
                label = f"AI turn ({detail['issue_category']})"
            recent_activity.append(
                RecentActivityItem(
                    id=a["id"],
                    event_type=a["event_type"],
                    title=label,
                    customer_id=a.get("customer_id"),
                    customer_name=a.get("customer_name"),
                    timestamp=a["created_at"],
                )
            )

        return AnalyticsOverviewResponse(
            total_customers=total_customers,
            total_conversations=total_conversations,
            active_conversations=active_conversations,
            total_issues=total_issues,
            resolved_issues=resolved_issues,
            unresolved_issues=unresolved_issues,
            issue_resolution_rate_pct=resolution_rate,
            total_recommendations=total_recs,
            confirmed_successful_recommendations=confirmed_success,
            confirmed_failed_recommendations=confirmed_failed,
            confirmed_attempted_recommendations=confirmed_attempted,
            unconfirmed_ai_suggestions=unconfirmed_ai,
            recommendation_success_rate_pct=rec_success_rate,
            recommendation_failure_rate_pct=rec_failure_rate,
            repeated_failed_recommendations_prevented=prevented_count,
            repeat_issue_customers_count=repeat_customers_count,
            average_resolution_time_minutes=avg_res_minutes,
            total_ai_messages=len(ai_msgs),
            total_tokens_used=total_tokens,
            daily_activity=daily_activity,
            top_failed_solutions=[SolutionOutcomeMetric(solution=r["solution_text"], count=int(r["c"])) for r in top_failed_rows],
            top_successful_solutions=[SolutionOutcomeMetric(solution=r["solution_text"], count=int(r["c"])) for r in top_succ_rows],
            recent_activity=recent_activity,
            metric_definitions={
                "issue_resolution_rate_pct": "Issues explicitly confirmed resolved via customer feedback / total issues.",
                "recommendation_success_rate_pct": "Confirmed successful recommendations / (confirmed successful + confirmed failed recommendations).",
                "repeated_failed_recommendations_prevented": "AI responses generated while blocking one or more prior confirmed failed steps without repeating them.",
                "average_resolution_time_minutes": "Mean time between issue creation and customer-confirmed resolution (null when no resolved issues exist).",
            },
        )

    def get_issue_breakdown(
        self,
        *,
        customer_id: str | None = None,
        days: int | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> AnalyticsIssuesResponse:
        start_bound, end_bound = _resolve_date_bounds(days=days, start_date=start_date, end_date=end_date)
        iss_where, iss_params = self._build_where(customer_id=customer_id, start_bound=start_bound, end_bound=end_bound)

        cat_rows = self.db.fetch_all(
            f"""
            SELECT
                category,
                COUNT(*) AS count,
                SUM(CASE WHEN status = 'resolved' THEN 1 ELSE 0 END) AS resolved_count,
                SUM(CASE WHEN status != 'resolved' THEN 1 ELSE 0 END) AS unresolved_count
            FROM issues
            {iss_where}
            GROUP BY category
            ORDER BY count DESC
            """,
            tuple(iss_params),
        )
        categories = [
            CategoryMetric(
                category=r["category"],
                count=int(r["count"]),
                resolved_count=int(r["resolved_count"] or 0),
                unresolved_count=int(r["unresolved_count"] or 0),
            )
            for r in cat_rows
        ]

        unres_suffix = "AND status != 'resolved'" if iss_where else "WHERE status != 'resolved'"
        unresolved_rows = self.db.fetch_all(
            f"""
            SELECT title, category, COUNT(*) AS occurrences
            FROM issues
            {iss_where} {unres_suffix}
            GROUP BY title, category
            ORDER BY occurrences DESC
            LIMIT 10
            """,
            tuple(iss_params),
        )
        unresolved = [
            UnresolvedIssueSummary(
                title=r["title"],
                category=r["category"],
                occurrences=int(r["occurrences"]),
            )
            for r in unresolved_rows
        ]

        cust_where, cust_params = self._build_where(alias="i", customer_id=customer_id, start_bound=start_bound, end_bound=end_bound)
        repeat_rows = self.db.fetch_all(
            f"""
            SELECT
                cp.id AS customer_id,
                cp.full_name AS customer_name,
                COUNT(i.id) AS issue_count,
                SUM(CASE WHEN i.status != 'resolved' THEN 1 ELSE 0 END) AS unresolved_count
            FROM customer_profiles cp
            JOIN issues i ON i.customer_id = cp.id
            {cust_where}
            GROUP BY cp.id, cp.full_name
            HAVING COUNT(i.id) > 1
            ORDER BY issue_count DESC
            LIMIT 10
            """,
            tuple(cust_params),
        )
        repeat_customers = [
            RepeatCustomerMetric(
                customer_id=r["customer_id"],
                customer_name=r["customer_name"],
                issue_count=int(r["issue_count"]),
                unresolved_count=int(r["unresolved_count"] or 0),
            )
            for r in repeat_rows
        ]

        return AnalyticsIssuesResponse(
            most_frequent_categories=categories,
            most_common_unresolved_issues=unresolved,
            repeat_customers=repeat_customers,
        )

    def get_intelligence_center_data(self, *, hindsight_health: dict[str, Any]) -> dict[str, Any]:
        recent_ai_rows = self.db.fetch_all(
            """
            SELECT m.id, m.conversation_id, m.customer_id, m.content, m.issue_category, m.metadata_json, m.created_at,
                   cp.full_name AS customer_name
            FROM messages m
            JOIN customer_profiles cp ON cp.id = m.customer_id
            WHERE m.sender_type = 'ai'
            ORDER BY m.created_at DESC
            LIMIT 15
            """
        )
        ai_history = []
        reflection_count = 0
        prevented_turns = 0
        for row in recent_ai_rows:
            meta = {}
            try:
                meta = json.loads(row["metadata_json"] or "{}")
            except Exception:
                pass
            if meta.get("used_reflection"):
                reflection_count += 1
            blocked = meta.get("blocked_failed_solutions") or []
            if blocked:
                prevented_turns += 1
            ai_history.append(
                {
                    "id": row["id"],
                    "conversation_id": row["conversation_id"],
                    "customer_id": row["customer_id"],
                    "customer_name": row["customer_name"],
                    "issue_category": row["issue_category"],
                    "recommended_action": meta.get("recommended_action"),
                    "reason": meta.get("reason_for_recommendation"),
                    "confidence": meta.get("confidence", "medium"),
                    "used_reflection": bool(meta.get("used_reflection", False)),
                    "blocked_failed_count": len(blocked),
                    "memory_available": meta.get("memory_available", True),
                    "token_usage": meta.get("token_usage") or {},
                    "created_at": row["created_at"],
                }
            )

        overview = self.get_overview()
        issues_breakdown = self.get_issue_breakdown()

        return {
            "agent_status": "configured" if self.settings.groq_api_key else "unconfigured",
            "model_config": {
                "model": self.settings.groq_model,
                "temperature": self.settings.groq_temperature,
                "max_tokens": self.settings.groq_max_tokens,
                "timeout_seconds": self.settings.groq_timeout_seconds,
                "recall_max_tokens": self.settings.hindsight_recall_max_tokens,
            },
            "hindsight_status": hindsight_health,
            "summary": {
                "recent_ai_responses": len(ai_history),
                "reflection_invocations_recent": reflection_count,
                "turns_blocking_failures_recent": prevented_turns,
                "total_tokens_used": overview.total_tokens_used,
                "repeated_failed_recommendations_prevented": overview.repeated_failed_recommendations_prevented,
            },
            "top_failed_solutions": [s.model_dump() for s in overview.top_failed_solutions],
            "top_successful_solutions": [s.model_dump() for s in overview.top_successful_solutions],
            "most_frequent_categories": [c.model_dump() for c in issues_breakdown.most_frequent_categories],
            "ai_response_history": ai_history,
        }
