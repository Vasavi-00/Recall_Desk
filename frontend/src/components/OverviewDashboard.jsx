import React, { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  BarChart3,
  Brain,
  CheckCircle2,
  ClipboardList,
  Clock,
  MessageSquare,
  Plus,
  Radar,
  RefreshCw,
  ShieldAlert,
  UserCheck,
  UserPlus,
  Users,
  XCircle,
} from "lucide-react";
import { api } from "../api/client";
import { useAuth } from "../context/AuthContext";
import { useRealtime } from "../context/RealtimeContext";
import { ChartCard, EmptyState, LoadingSkeleton, OutcomeBadge, StatCard } from "./ui/Primitives";

function ActivityChart({ points }) {
  if (!points || points.length === 0) {
    return <EmptyState icon={Activity} title="No support activity yet" description="Conversations and issue resolutions will appear here automatically once sessions start." />;
  }
  const maxVal = Math.max(1, ...points.map((p) => Math.max(p.conversations, p.issues)));
  const w = 540;
  const h = 170;
  const padX = 28;
  const padY = 20;
  const usableW = w - padX * 2;
  const usableH = h - padY * 2;

  const toCoords = (vals) =>
    vals.map((v, i) => {
      const x = points.length === 1 ? padX + usableW / 2 : padX + (i / (points.length - 1)) * usableW;
      const y = padY + usableH - (v / maxVal) * usableH;
      return `${x},${y}`;
    });

  const convPts = toCoords(points.map((p) => p.conversations));
  const resPts = toCoords(points.map((p) => p.resolved_issues));

  return (
    <div>
      <svg viewBox={`0 0 ${w} ${h}`} style={{ width: "100%", height: "auto", overflow: "visible" }} aria-label="Support activity over time">
        {[0, 0.5, 1].map((ratio) => {
          const y = padY + usableH * (1 - ratio);
          return <line key={ratio} x1={padX} y1={y} x2={w - padX} y2={y} stroke="var(--border)" strokeDasharray="3 3" />;
        })}
        {points.length > 1 && (
          <>
            <polyline fill="none" stroke="var(--accent)" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" points={convPts.join(" ")} />
            <polyline fill="none" stroke="var(--success)" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" points={resPts.join(" ")} />
          </>
        )}
        {points.map((p, i) => {
          const x = points.length === 1 ? padX + usableW / 2 : padX + (i / (points.length - 1)) * usableW;
          const yC = padY + usableH - (p.conversations / maxVal) * usableH;
          const yR = padY + usableH - (p.resolved_issues / maxVal) * usableH;
          return (
            <g key={p.date}>
              <circle cx={x} cy={yC} r="4" fill="var(--accent)" />
              <circle cx={x} cy={yR} r="3.5" fill="var(--success)" />
              <text x={x} y={h - 2} textAnchor="middle" fontSize="10" fill="var(--text-muted)">
                {p.date.slice(5)}
              </text>
            </g>
          );
        })}
      </svg>
      <div style={{ display: "flex", gap: 16, fontSize: "0.78rem", color: "var(--text-secondary)", marginTop: 6 }}>
        <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
          <span style={{ width: 9, height: 9, borderRadius: 3, background: "var(--accent)" }} /> Conversations
        </span>
        <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
          <span style={{ width: 9, height: 9, borderRadius: 3, background: "var(--success)" }} /> Resolved Issues
        </span>
      </div>
    </div>
  );
}

function ResolutionRing({ resolved, unresolved }) {
  const total = resolved + unresolved;
  if (total === 0) {
    return <EmptyState icon={CheckCircle2} title="No issues tracked yet" description="Resolution performance will populate once customer issues are logged." />;
  }
  const r = 48;
  const c = 2 * Math.PI * r;
  const resDash = (resolved / total) * c;
  const pct = Math.round((resolved / total) * 100);

  return (
    <div style={{ display: "flex", alignItems: "center", gap: 22, flexWrap: "wrap" }}>
      <svg width="130" height="130" viewBox="0 0 130 130" aria-label="Resolved vs unresolved ratio">
        <circle cx="65" cy="65" r={r} fill="none" stroke="var(--warning-light)" strokeWidth="16" />
        <circle
          cx="65"
          cy="65"
          r={r}
          fill="none"
          stroke="var(--success)"
          strokeWidth="16"
          strokeDasharray={`${resDash} ${c - resDash}`}
          transform="rotate(-90 65 65)"
        />
        <text x="65" y="62" textAnchor="middle" fontSize="19" fontWeight="800" fill="var(--text)">
          {pct}%
        </text>
        <text x="65" y="79" textAnchor="middle" fontSize="10" fill="var(--text-secondary)">
          Resolved
        </text>
      </svg>
      <div style={{ display: "grid", gap: 10, flex: 1, minWidth: 160 }}>
        <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.86rem" }}>
          <span style={{ color: "var(--text-secondary)" }}>Confirmed Resolved</span>
          <strong className="tabular" style={{ color: "var(--success)" }}>{resolved}</strong>
        </div>
        <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.86rem" }}>
          <span style={{ color: "var(--text-secondary)" }}>Open / Unresolved</span>
          <strong className="tabular" style={{ color: "var(--warning)" }}>{unresolved}</strong>
        </div>
      </div>
    </div>
  );
}

export function OverviewDashboard({ onNavigate, onOpenConversation }) {
  const { user, isAdmin } = useAuth();
  const { subscribe } = useRealtime();
  const [days, setDays] = useState(30);
  const [data, setData] = useState(null);
  const [recentConvs, setRecentConvs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [ws, convs] = await Promise.all([
        api.getWorkspaceOverview(days),
        api.listConversations({ limit: 6, offset: 0 }),
      ]);
      setData(ws);
      setRecentConvs(convs.items || []);
    } catch (err) {
      setError(err.message || "Failed to load dashboard overview");
    } finally {
      setLoading(false);
    }
  }, [days]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    return subscribe((evt) => {
      if (
        [
          "message.completed",
          "resolution.updated",
          "promise.created",
          "promise.updated",
          "escalation.created",
          "agent.connected",
        ].includes(evt.type)
      ) {
        load();
      }
    });
  }, [subscribe, load]);

  const today = new Date().toLocaleDateString(undefined, {
    weekday: "long",
    month: "short",
    day: "numeric",
    year: "numeric",
  });

  if (loading) return <LoadingSkeleton rows={4} height={90} />;
  if (error) {
    const isRouteMissing = error.toLowerCase().includes("not found");
    return (
      <div className="card" style={{ padding: 22, display: "grid", gap: 10 }}>
        <div style={{ color: "var(--error)", fontWeight: 600 }}>
          {isRouteMissing
            ? "Backend API endpoint returned Not Found (port 8000 may be running an older or different server)."
            : error}
        </div>
        <div style={{ fontSize: "0.84rem", color: "var(--text-secondary)" }}>
          Ensure the RecallDesk FastAPI backend is running on <code>http://127.0.0.1:8000</code> (stop any older process on port 8000 and restart it), then retry.
        </div>
        <div>
          <button type="button" className="btn btn-primary btn-sm" onClick={load}>
            <RefreshCw size={14} /> Retry
          </button>
        </div>
      </div>
    );
  }

  const ov = data?.overview || {};
  const iss = data?.issues || {};
  const intel = data?.intelligence_summary || {};
  const promisesSum = intel.promises || {};
  const escSum = intel.escalations || {};
  const radarSum = intel.radar || {};
  const effortSum = intel.effort_shield || {};

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      {/* Top Greeting + Quick Actions */}
      <div className="card" style={{ padding: "20px 22px", display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 16 }}>
        <div>
          <div style={{ fontSize: "0.78rem", color: "var(--text-secondary)", fontWeight: 600 }}>
            {today} • {isAdmin ? "Support Administration Workspace" : `Memory Bank: ${user?.bank_id}`}
          </div>
          <h1 style={{ fontSize: "1.45rem", marginTop: 4 }}>
            Good day, {user?.full_name}
          </h1>
          <p style={{ fontSize: "0.88rem", color: "var(--text-secondary)", marginTop: 3 }}>
            Real-time persistent memory continuity, resolution performance, and support insights.
          </p>
        </div>

        <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
          <div style={{ display: "inline-flex", background: "var(--surface-subtle)", padding: 3, borderRadius: 8, border: "1px solid var(--border)" }}>
            {[7, 30, 90].map((d) => (
              <button
                key={d}
                type="button"
                className={`btn btn-sm ${days === d ? "btn-primary" : "btn-ghost"}`}
                style={{ padding: "3px 9px", fontSize: "0.75rem" }}
                onClick={() => setDays(d)}
              >
                {d}d
              </button>
            ))}
          </div>
          <button type="button" className="btn btn-primary btn-sm" onClick={() => onNavigate("support")}>
            <Plus size={14} /> New Conversation
          </button>
          {isAdmin && (
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => onNavigate("customers")}>
              <UserPlus size={14} /> Add Customer
            </button>
          )}
          {isAdmin && (
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => onNavigate("analytics")}>
              <BarChart3 size={14} /> View Analytics
            </button>
          )}
          <button type="button" className="btn btn-secondary btn-sm" onClick={load}>
            <RefreshCw size={14} /> Refresh
          </button>
        </div>
      </div>

      {/* 6 KPI Cards */}
      <div className="kpi-grid-6">
        <StatCard label="Total Customers" value={ov.total_customers ?? 0} icon={Users} hint={`${ov.repeat_issue_customers_count || 0} with repeat issues`} />
        <StatCard label="Active Conversations" value={ov.active_conversations ?? 0} icon={MessageSquare} tone="accent" hint={`${ov.total_conversations ?? 0} total conversations`} />
        <StatCard label="Resolved Issues" value={ov.resolved_issues ?? 0} icon={CheckCircle2} tone="success" hint="Explicitly confirmed by customers" />
        <StatCard label="Unresolved Issues" value={ov.unresolved_issues ?? 0} icon={XCircle} tone="warning" hint={`${ov.repeated_failed_recommendations_prevented || 0} repeated failures prevented`} />
        <StatCard
          label="Resolution Success Rate"
          value={ov.issue_resolution_rate_pct !== null && ov.issue_resolution_rate_pct !== undefined ? `${ov.issue_resolution_rate_pct}%` : "Unavailable"}
          icon={Brain}
          tone="accent"
          hint={ov.recommendation_success_rate_pct !== null && ov.recommendation_success_rate_pct !== undefined ? `Rec success: ${ov.recommendation_success_rate_pct}%` : "Awaiting verified feedback"}
        />
        <StatCard
          label="Avg Resolution Time"
          value={ov.average_resolution_time_minutes !== null && ov.average_resolution_time_minutes !== undefined ? `${ov.average_resolution_time_minutes}m` : "Unavailable"}
          icon={Clock}
          hint="Based on verified issue timestamps"
        />
      </div>

      {/* Autonomous Support Intelligence Quick Strip */}
      <div className="kpi-grid-4">
        <div
          className="card"
          style={{ padding: 14, cursor: "pointer", display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10 }}
          onClick={() => onNavigate("promises")}
        >
          <div>
            <div style={{ fontSize: "0.75rem", color: "var(--text-secondary)", fontWeight: 600 }}>Promise Ledger</div>
            <div style={{ fontSize: "1.25rem", fontWeight: 800, marginTop: 2 }}>
              {promisesSum.pending ?? 0} <span style={{ fontSize: "0.78rem", fontWeight: 500, color: (promisesSum.overdue || 0) > 0 ? "var(--error)" : "var(--text-secondary)" }}>pending ({promisesSum.overdue ?? 0} overdue)</span>
            </div>
          </div>
          <ClipboardList size={18} color="var(--accent)" />
        </div>

        <div
          className="card"
          style={{ padding: 14, cursor: "pointer", display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10 }}
          onClick={() => onNavigate(isAdmin ? "handoffs" : "dna")}
        >
          <div>
            <div style={{ fontSize: "0.75rem", color: "var(--text-secondary)", fontWeight: 600 }}>Human Handoffs</div>
            <div style={{ fontSize: "1.25rem", fontWeight: 800, marginTop: 2 }}>
              {escSum.open ?? 0} <span style={{ fontSize: "0.78rem", fontWeight: 500, color: "var(--text-secondary)" }}>open ({escSum.connected ?? 0} joined)</span>
            </div>
          </div>
          <UserCheck size={18} color="var(--warning)" />
        </div>

        <div
          className="card"
          style={{ padding: 14, cursor: "pointer", display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10 }}
          onClick={() => onNavigate(isAdmin ? "radar" : "knowledge")}
        >
          <div>
            <div style={{ fontSize: "0.75rem", color: "var(--text-secondary)", fontWeight: 600 }}>{isAdmin ? "Problem Radar" : "Knowledge Base"}</div>
            <div style={{ fontSize: "1.25rem", fontWeight: 800, marginTop: 2 }}>
              {isAdmin ? (radarSum.active_alerts ?? 0) : "Playbooks"} <span style={{ fontSize: "0.78rem", fontWeight: 500, color: (radarSum.high_severity ?? 0) > 0 ? "var(--error)" : "var(--text-secondary)" }}>{isAdmin ? `alerts (${radarSum.high_severity ?? 0} high)` : "verified steps"}</span>
            </div>
          </div>
          {isAdmin ? <Radar size={18} color={(radarSum.high_severity || 0) > 0 ? "var(--error)" : "var(--accent)"} /> : <AlertTriangle size={18} color="var(--accent)" />}
        </div>

        <div
          className="card"
          style={{ padding: 14, cursor: "pointer", display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10 }}
          onClick={() => onNavigate("twin")}
        >
          <div>
            <div style={{ fontSize: "0.75rem", color: "var(--text-secondary)", fontWeight: 600 }}>Effort Shield &amp; Twin</div>
            <div style={{ fontSize: "1.25rem", fontWeight: 800, marginTop: 2 }}>
              {effortSum.blocked_failed_steps_total ?? 0} <span style={{ fontSize: "0.78rem", fontWeight: 500, color: "var(--success)" }}>failed steps blocked</span>
            </div>
          </div>
          <ShieldAlert size={18} color="var(--success)" />
        </div>
      </div>

      {/* Charts */}
      <div className="grid-asymmetric">
        <ChartCard title="Support Activity Over Time" subtitle={`Daily conversations and verified resolutions (last ${days} days)`}>
          <ActivityChart points={ov.daily_activity} />
        </ChartCard>

        <ChartCard title="Resolution Performance" subtitle="Customer-confirmed resolved vs. open/unresolved issues">
          <ResolutionRing resolved={ov.resolved_issues ?? 0} unresolved={ov.unresolved_issues ?? 0} />
        </ChartCard>
      </div>

      {/* Recent Conversations & AI Insights / Recent Activity */}
      <div className="grid-asymmetric">
        <ChartCard
          title="Recent Conversations"
          subtitle="Click any session to open in the AI Support Workspace"
          action={
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => onNavigate("conversations")}>
              View All
            </button>
          }
        >
          {recentConvs.length === 0 ? (
            <EmptyState icon={MessageSquare} title="No conversations yet" description="Start a new support conversation to see live tracking here." />
          ) : (
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Customer</th>
                    <th>Issue</th>
                    <th>Status</th>
                    <th>Agent</th>
                    <th>Last Activity</th>
                  </tr>
                </thead>
                <tbody>
                  {recentConvs.map((c) => (
                    <tr key={c.id} style={{ cursor: "pointer" }} onClick={() => onOpenConversation(c.id)}>
                      <td><strong>{c.customer_name || "Customer"}</strong></td>
                      <td style={{ maxWidth: 230, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{c.title}</td>
                      <td><OutcomeBadge status={c.status} /></td>
                      <td><span className="badge badge-neutral">RecallDesk AI</span></td>
                      <td className="tabular" style={{ fontSize: "0.79rem", color: "var(--text-secondary)" }}>
                        {new Date(c.updated_at).toLocaleString()}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </ChartCard>

        <div style={{ display: "grid", gap: 18 }}>
          <ChartCard title="AI Intelligence Insights" subtitle="Observed directly from verified outcomes and issue logs">
            <div style={{ display: "grid", gap: 10, fontSize: "0.85rem" }}>
              <div style={{ padding: 11, borderRadius: 9, background: "var(--error-light)", border: "1px solid var(--error-border)" }}>
                <div style={{ fontWeight: 700, color: "var(--error)", display: "flex", alignItems: "center", gap: 6 }}>
                  <ShieldAlert size={14} /> Frequently Unsuccessful Solutions
                </div>
                <div style={{ marginTop: 4, color: "var(--text-secondary)" }}>
                  {ov.top_failed_solutions?.length
                    ? ov.top_failed_solutions.slice(0, 3).map((s) => `${s.solution} (${s.count}x)`).join(" • ")
                    : "No confirmed failed steps recorded yet."}
                </div>
              </div>

              <div style={{ padding: 11, borderRadius: 9, background: "var(--success-light)", border: "1px solid var(--success-border)" }}>
                <div style={{ fontWeight: 700, color: "var(--success)", display: "flex", alignItems: "center", gap: 6 }}>
                  <CheckCircle2 size={14} /> Proven Successful Patterns
                </div>
                <div style={{ marginTop: 4, color: "var(--text-secondary)" }}>
                  {ov.top_successful_solutions?.length
                    ? ov.top_successful_solutions.slice(0, 3).map((s) => `${s.solution} (${s.count}x)`).join(" • ")
                    : "No confirmed successful steps recorded yet."}
                </div>
              </div>

              <div style={{ padding: 11, borderRadius: 9, background: "var(--bg)", border: "1px solid var(--border)" }}>
                <div style={{ fontWeight: 700 }}>Top Issue Categories</div>
                <div style={{ marginTop: 4, color: "var(--text-secondary)" }}>
                  {iss.most_frequent_categories?.length
                    ? iss.most_frequent_categories.slice(0, 4).map((c) => `${c.category.replace(/_/g, " ")} (${c.count})`).join(" • ")
                    : "No categories recorded yet."}
                </div>
              </div>
            </div>
          </ChartCard>

          <ChartCard title="Recent Customer Activity" subtitle="Latest verified feedback, turns, and profile events">
            {ov.recent_activity?.length ? (
              <div style={{ display: "grid", gap: 8 }}>
                {ov.recent_activity.slice(0, 5).map((act) => (
                  <div key={act.id} style={{ display: "flex", justifyContent: "space-between", gap: 10, fontSize: "0.82rem", borderBottom: "1px solid var(--border)", paddingBottom: 7 }}>
                    <span>
                      <strong>{act.customer_name || "Workspace"}</strong> — {act.title}
                    </span>
                    <span className="tabular" style={{ color: "var(--text-muted)", whiteSpace: "nowrap" }}>
                      {new Date(act.timestamp).toLocaleTimeString()}
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <p style={{ fontSize: "0.84rem", color: "var(--text-muted)" }}>No recent activity recorded.</p>
            )}
          </ChartCard>
        </div>
      </div>
    </div>
  );
}
