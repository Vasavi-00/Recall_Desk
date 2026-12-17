"""Privacy-preserving Collective Intelligence & Proactive Problem Radar (Admin-only)."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from app.database.connection import DatabaseManager


class CollectiveAndRadarService:
    """Aggregates anonymized cross-customer incident clusters with strict PII stripping."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def get_collective_intelligence(self) -> dict[str, Any]:
        fps = self.db.fetch_all(
            "SELECT customer_id, issue_category, primary_issue, symptoms_json, error_codes_json, environment_json, fingerprint_hash, severity, updated_at FROM issue_fingerprints"
        )
        attempts = self.db.fetch_all(
            "SELECT fingerprint_id, proposed_solution, outcome_state FROM resolution_attempts"
        )
        fp_id_map = {
            r["id"]: r["fingerprint_hash"]
            for r in self.db.fetch_all("SELECT id, fingerprint_hash FROM issue_fingerprints")
        }

        clusters: dict[str, dict[str, Any]] = {}
        for fp in fps:
            h = fp["fingerprint_hash"]
            entry = clusters.setdefault(
                h,
                {
                    "fingerprint_hash": h,
                    "issue_category": fp["issue_category"],
                    "primary_issue": fp["primary_issue"],
                    "affected_customer_ids": set(),
                    "incident_count": 0,
                    "symptoms": set(),
                    "error_codes": set(),
                    "versions": set(),
                    "operating_systems": set(),
                    "severities": [],
                    "last_seen_at": fp["updated_at"],
                },
            )
            entry["affected_customer_ids"].add(fp["customer_id"])
            entry["incident_count"] += 1
            entry["severities"].append(fp.get("severity") or "medium")
            if fp["updated_at"] > entry["last_seen_at"]:
                entry["last_seen_at"] = fp["updated_at"]
            for s in json.loads(fp.get("symptoms_json") or "[]"):
                entry["symptoms"].add(s)
            for e in json.loads(fp.get("error_codes_json") or "[]"):
                entry["error_codes"].add(e)
            env = json.loads(fp.get("environment_json") or "{}")
            if env.get("app_version"):
                entry["versions"].add(env["app_version"])
            if env.get("os"):
                entry["operating_systems"].add(env["os"])

        outcomes_by_hash: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        solutions_by_hash: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        for att in attempts:
            fh = fp_id_map.get(att.get("fingerprint_id") or "")
            if not fh:
                continue
            outcomes_by_hash[fh][att["outcome_state"]] += 1
            if att["outcome_state"] == "confirmed_successful":
                solutions_by_hash[fh][att["proposed_solution"]] += 1

        patterns: list[dict[str, Any]] = []
        for h, c in clusters.items():
            cust_count = len(c["affected_customer_ids"])
            succ_map = dict(solutions_by_hash.get(h, {}))
            validated_fixes = sorted(succ_map.keys(), key=lambda k: succ_map[k], reverse=True)
            if cust_count >= 3:
                status = "confirmed_incident" if not validated_fixes else "validated_pattern"
            elif cust_count >= 2:
                status = "validated_pattern" if validated_fixes else "emerging_pattern"
            else:
                status = "suspected_pattern"

            patterns.append(
                {
                    "fingerprint_hash": h,
                    "issue_category": c["issue_category"],
                    "primary_issue": c["primary_issue"],
                    "status": status,
                    "affected_customers": cust_count,
                    "incident_volume": c["incident_count"],
                    "symptoms": sorted(c["symptoms"]),
                    "error_codes": sorted(c["error_codes"]),
                    "affected_versions": sorted(c["versions"]),
                    "affected_operating_systems": sorted(c["operating_systems"]),
                    "validated_resolutions": validated_fixes[:3],
                    "outcome_counts": dict(outcomes_by_hash.get(h, {})),
                    "last_seen_at": c["last_seen_at"],
                }
            )

        patterns.sort(key=lambda p: (p["affected_customers"], p["incident_volume"]), reverse=True)
        return {
            "total_clusters": len(patterns),
            "patterns": patterns,
        }

    def get_proactive_radar(self) -> dict[str, Any]:
        collective = self.get_collective_intelligence()
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=48)).isoformat()
        open_issues = int(
            (self.db.fetch_one("SELECT COUNT(*) AS c FROM issues WHERE status != 'resolved'") or {}).get("c", 0)
        )
        recent_escalations = int(
            (self.db.fetch_one("SELECT COUNT(*) AS c FROM escalations WHERE status != 'RESOLVED'") or {}).get("c", 0)
        )

        alerts: list[dict[str, Any]] = []
        for pat in collective["patterns"]:
            is_multi_customer = pat["affected_customers"] >= 2
            is_recent_cluster = (pat["last_seen_at"] or "") >= cutoff and pat["incident_volume"] >= 2
            failed_cnt = pat["outcome_counts"].get("failed", 0)
            if is_multi_customer or is_recent_cluster or failed_cnt >= 2:
                severity = (
                    "critical"
                    if (pat["affected_customers"] >= 3 or failed_cnt >= 3)
                    else "high"
                    if (is_multi_customer or failed_cnt >= 2)
                    else "medium"
                )
                segments = []
                if pat["affected_versions"]:
                    segments.append(f"Versions: {', '.join(pat['affected_versions'])}")
                if pat["affected_operating_systems"]:
                    segments.append(f"OS: {', '.join(pat['affected_operating_systems'])}")
                if pat["error_codes"]:
                    segments.append(f"Error codes: {', '.join(pat['error_codes'])}")

                alerts.append(
                    {
                        "id": f"rad_{pat['fingerprint_hash'][:10]}",
                        "title": f"{pat['primary_issue'].replace('_', ' ').title()} ({pat['issue_category']})",
                        "severity": severity,
                        "status": pat["status"],
                        "affected_customers": pat["affected_customers"],
                        "incident_volume": pat["incident_volume"],
                        "failed_attempts": failed_cnt,
                        "affected_segments": segments or ["General workspace"],
                        "evidence": (
                            f"{pat['incident_volume']} incident(s) across {pat['affected_customers']} anonymized customer(s); "
                            f"{failed_cnt} failed troubleshooting attempt(s)."
                        ),
                        "recommended_investigation": (
                            f"Review shared diagnostic logs for {pat['primary_issue']}"
                            + (f" on version {', '.join(pat['affected_versions'])}" if pat["affected_versions"] else "")
                        ),
                        "detected_at": pat["last_seen_at"],
                    }
                )

        return {
            "alerts": alerts,
            "summary": {
                "active_alerts": len(alerts),
                "open_issues": open_issues,
                "active_escalations": recent_escalations,
                "disclaimer": "Alerts reflect verified internal ticket records only; external monitoring is not connected.",
            },
        }
