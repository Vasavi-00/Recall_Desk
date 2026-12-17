import React, { useCallback, useEffect, useState } from "react";
import { CheckCircle2, ChevronDown, ChevronUp, Clock, RefreshCw, ShieldAlert, TrendingUp, XCircle } from "lucide-react";
import { api } from "../api/client";
import { useRealtime } from "../context/RealtimeContext";
import { ChartCard, EmptyState, LoadingSkeleton, StatCard } from "./ui/Primitives";

function fmt(val, suffix = "") {
  if (val === null || val === undefined) return "Unavailable";
  return `${val}${suffix}`;
}

function OutcomeComparisonChart({ success, failed, attempted, unconfirmed }) {
  const total = success + failed + attempted + unconfirmed;
  if (total === 0) return <EmptyState title="No recommendations yet" description="Metrics appear once AI support turns are generated." />;
  const r = 50;
  const c = 2 * Math.PI * r;
  const segs = [
    { label: "Confirmed Successful", value: success, color: "var(--success)" },
    { label: "Confirmed Failed", value: failed, color: "var(--error)" },
    { label: "Confirmed Attempted", value: attempted, color: "var(--accent)" },
    { label: "Unconfirmed AI Suggested", value: unconfirmed, color: "#D6D8E5" },
  ];
  let acc = 0;
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 22, flexWrap: "wrap" }}>
      <svg width="136" height="136" viewBox="0 0 136 136">
        <circle cx="68" cy="68" r={r} fill="none" stroke="var(--bg)" strokeWidth="18" />
        {segs.map((s) => {
          if (!s.value) return null;
          const dash = (s.value / total) * c;
          const off = -acc;
          acc += dash;
          return <circle key={s.label} cx="68" cy="68" r={r} fill="none" stroke={s.color} strokeWidth="18" strokeDasharray={`${dash} ${c - dash}`} strokeDashoffset={off} transform="rotate(-90 68 68)" />;
        })}
        <text x="68" y="65" textAnchor="middle" fontSize="19" fontWeight="800" fill="var(--text)">{total}</text>
        <text x="68" y="82" textAnchor="middle" fontSize="10" fill="var(--text-secondary)">Recommendations</text>
      </svg>
      <div style={{ display: "grid", gap: 8, flex: 1, minWidth: 180 }}>
        {segs.map((s) => (
          <div key={s.label} style={{ display: "flex", justifyContent: "space-between", fontSize: "0.84rem" }}>
            <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
              <span style={{ width: 10, height: 10, borderRadius: 3, background: s.color }} />
              {s.label}
            </span>
            <strong className="tabular">{s.value}</strong>
          </div>
        ))}
      </div>
    </div>
  );
}

export function AdminDashboard() {
  const { subscribe } = useRealtime();
  const [rangeMode, setRangeMode] = useState("30"); // 7 | 30 | 90 | custom
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [overview, setOverview] = useState(null);
  const [issues, setIssues] = useState(null);
  const [loading, setLoading] = useState(true);
  const [showDefs, setShowDefs] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const params =
        rangeMode === "custom"
          ? { startDate: startDate ? `${startDate}T00:00:00` : "", endDate: endDate ? `${endDate}T23:59:59` : "" }
          : { days: Number(rangeMode) };
      const [ov, iss] = await Promise.all([api.getAnalyticsOverview(params), api.getAnalyticsIssues(params)]);
      setOverview(ov);
      setIssues(iss);
    } catch (err) {
      setError(err.message || "Failed to load analytics");
    } finally {
      setLoading(false);
    }
  }, [rangeMode, startDate, endDate]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    return subscribe((ev) => {
      if (["message.completed", "resolution.updated", "promise.updated", "escalation.created"].includes(ev.type)) {
        load();
      }
    });
  }, [subscribe, load]);

  if (loading) return <LoadingSkeleton rows={4} height={96} />;
  if (error) return <div className="card" style={{ padding: 20, color: "var(--error)" }}>{error}</div>;

  const maxCat = Math.max(1, ...(issues?.most_frequent_categories || []).map((c) => c.count));

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      <div className="card" style={{ padding: 14, display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
          {[
            ["7", "Last 7 days"],
            ["30", "Last 30 days"],
            ["90", "Last 90 days"],
            ["custom", "Custom range"],
          ].map(([val, lbl]) => (
            <button key={val} type="button" className={`btn btn-sm ${rangeMode === val ? "btn-primary" : "btn-secondary"}`} onClick={() => setRangeMode(val)}>
              {lbl}
            </button>
          ))}
          {rangeMode === "custom" && (
            <>
              <input className="input" style={{ width: 145, padding: "5px 9px" }} type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} />
              <input className="input" style={{ width: 145, padding: "5px 9px" }} type="date" value={endDate} onChange={(e) => setEndDate(e.target.value)} />
            </>
          )}
        </div>
        <button type="button" className="btn btn-secondary btn-sm" onClick={load}>
          <RefreshCw size={14} /> Refresh
        </button>
      </div>

      <div className="kpi-grid-4">
        <StatCard label="Resolution Rate" value={fmt(overview.issue_resolution_rate_pct, "%")} icon={CheckCircle2} tone="success" hint={`${overview.resolved_issues} resolved / ${overview.unresolved_issues} open or unresolved`} />
        <StatCard label="Confirmed Success / Failed" value={`${overview.confirmed_successful_recommendations} / ${overview.confirmed_failed_recommendations}`} icon={TrendingUp} tone="accent" hint={`Success rate: ${fmt(overview.recommendation_success_rate_pct, "%")}`} />
        <StatCard label="Repeated Failures Prevented" value={overview.repeated_failed_recommendations_prevented} icon={ShieldAlert} tone="warning" hint={`${overview.repeat_issue_customers_count} repeat customers`} />
        <StatCard label="Avg Resolution Time" value={fmt(overview.average_resolution_time_minutes, " min")} icon={Clock} hint={`${overview.total_conversations} conversations • ${overview.total_tokens_used} tokens`} />
      </div>

      <div className="two-col">
        <ChartCard title="Outcome Comparison" subtitle="AI suggestions stay separate from customer-verified outcomes">
          <OutcomeComparisonChart
            success={overview.confirmed_successful_recommendations}
            failed={overview.confirmed_failed_recommendations}
            attempted={overview.confirmed_attempted_recommendations}
            unconfirmed={overview.unconfirmed_ai_suggestions}
          />
        </ChartCard>

        <ChartCard title="Issue Category Distribution" subtitle="Total, resolved, and unresolved counts by category">
          {issues.most_frequent_categories.length === 0 ? (
            <EmptyState title="No issue categories yet" />
          ) : (
            <div style={{ display: "grid", gap: 12 }}>
              {issues.most_frequent_categories.map((cat) => (
                <div key={cat.category}>
                  <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.84rem", marginBottom: 4 }}>
                    <strong style={{ textTransform: "capitalize" }}>{cat.category.replace(/_/g, " ")}</strong>
                    <span className="tabular" style={{ color: "var(--text-secondary)" }}>
                      {cat.count} ({cat.resolved_count} resolved, {cat.unresolved_count} unresolved)
                    </span>
                  </div>
                  <div className="bar-track">
                    <div className="bar-fill" style={{ width: `${Math.round((cat.count / maxCat) * 100)}%` }} />
                  </div>
                </div>
              ))}
            </div>
          )}
        </ChartCard>
      </div>

      <div className="two-col">
        <ChartCard title="Frequently Failed Troubleshooting Steps" subtitle="Verified unsuccessful steps across customer feedback">
          {overview.top_failed_solutions?.length ? (
            <div style={{ display: "grid", gap: 8 }}>
              {overview.top_failed_solutions.map((s) => (
                <div key={s.solution} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", padding: "9px 12px", borderRadius: 8, background: "var(--error-light)", border: "1px solid var(--error-border)", fontSize: "0.85rem" }}>
                  <span>{s.solution}</span>
                  <span className="badge badge-error tabular">{s.count}x failed</span>
                </div>
              ))}
            </div>
          ) : (
            <p style={{ color: "var(--text-muted)", fontSize: "0.86rem" }}>No confirmed failures in this time window.</p>
          )}
        </ChartCard>

        <ChartCard title="Most Successful Troubleshooting Steps" subtitle="Steps explicitly confirmed as resolving customer issues">
          {overview.top_successful_solutions?.length ? (
            <div style={{ display: "grid", gap: 8 }}>
              {overview.top_successful_solutions.map((s) => (
                <div key={s.solution} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", padding: "9px 12px", borderRadius: 8, background: "var(--success-light)", border: "1px solid var(--success-border)", fontSize: "0.85rem" }}>
                  <span>{s.solution}</span>
                  <span className="badge badge-success tabular">{s.count}x worked</span>
                </div>
              ))}
            </div>
          ) : (
            <p style={{ color: "var(--text-muted)", fontSize: "0.86rem" }}>No confirmed successes in this time window.</p>
          )}
        </ChartCard>
      </div>

      <div className="two-col">
        <ChartCard title="Most Common Unresolved Issues">
          {issues.most_common_unresolved_issues.length === 0 ? (
            <p style={{ color: "var(--text-muted)", fontSize: "0.86rem" }}>No unresolved issues recorded.</p>
          ) : (
            <div className="table-wrap">
              <table className="data-table">
                <thead><tr><th>Issue</th><th>Category</th><th>Occurrences</th></tr></thead>
                <tbody>
                  {issues.most_common_unresolved_issues.map((u, i) => (
                    <tr key={i}><td><strong>{u.title}</strong></td><td>{u.category.replace(/_/g, " ")}</td><td className="tabular">{u.occurrences}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </ChartCard>

        <ChartCard title="Recurring Issue Customers">
          {issues.repeat_customers.length === 0 ? (
            <p style={{ color: "var(--text-muted)", fontSize: "0.86rem" }}>No repeat issue customers recorded.</p>
          ) : (
            <div className="table-wrap">
              <table className="data-table">
                <thead><tr><th>Customer</th><th>Total Issues</th><th>Unresolved</th></tr></thead>
                <tbody>
                  {issues.repeat_customers.map((rc) => (
                    <tr key={rc.customer_id}><td><strong>{rc.customer_name}</strong></td><td className="tabular">{rc.issue_count}</td><td className="tabular">{rc.unresolved_count}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </ChartCard>
      </div>

      <div className="card" style={{ padding: 16 }}>
        <button type="button" className="btn btn-ghost btn-sm" style={{ paddingLeft: 0 }} onClick={() => setShowDefs((s) => !s)}>
          {showDefs ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
          <strong>Metric Definitions (Calculated Strictly From Persisted Records)</strong>
        </button>
        {showDefs && (
          <div style={{ display: "grid", gap: 6, marginTop: 10, fontSize: "0.82rem", color: "var(--text-secondary)" }}>
            {Object.entries(overview.metric_definitions || {}).map(([k, v]) => (
              <div key={k}><code>{k}</code>: {v}</div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
