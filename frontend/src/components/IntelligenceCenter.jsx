import React, { useCallback, useEffect, useState } from "react";
import { Activity, Brain, Cpu, RefreshCw, ShieldAlert } from "lucide-react";
import { api } from "../api/client";
import { ChartCard, EmptyState, LoadingSkeleton, StatCard } from "./ui/Primitives";

export function IntelligenceCenter() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const res = await api.getIntelligenceOverview();
      setData(res);
    } catch (err) {
      setError(err.message || "Failed to load AI Intelligence Center");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  if (loading) return <LoadingSkeleton rows={4} height={85} />;
  if (error) return <div className="card" style={{ padding: 20, color: "var(--error)" }}>{error}</div>;

  const hsAvailable = Boolean(data.hindsight_status?.available);
  const agentConfigured = data.agent_status === "configured";

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      <div className="card" style={{ padding: 18, display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
          <span className={`badge ${agentConfigured ? "badge-success" : "badge-error"}`}>
            <Cpu size={13} /> Groq Agent: {agentConfigured ? "Configured" : "Unconfigured"}
          </span>
          <span className={`badge ${hsAvailable ? "badge-success" : "badge-error"}`}>
            <Brain size={13} /> Hindsight Memory: {hsAvailable ? `Healthy (${data.hindsight_status?.api_version || "v1"})` : "Unavailable"}
          </span>
        </div>
        <button type="button" className="btn btn-secondary btn-sm" onClick={load}>
          <RefreshCw size={14} /> Refresh Status
        </button>
      </div>

      {!hsAvailable && (
        <div className="card" style={{ padding: 14, background: "var(--error-light)", borderColor: "var(--error-border)", color: "var(--error)", fontSize: "0.86rem" }}>
          <strong>Memory Connection Unavailable:</strong> {data.hindsight_status?.detail || "Hindsight API did not respond."}
        </div>
      )}

      <div className="kpi-grid-4">
        <StatCard label="Recent AI Responses" value={data.summary?.recent_ai_responses ?? 0} icon={Activity} />
        <StatCard label="Reflection Invocations" value={data.summary?.reflection_invocations_recent ?? 0} icon={Brain} tone="accent" />
        <StatCard label="Repeat Failures Prevented" value={data.summary?.repeated_failed_recommendations_prevented ?? 0} icon={ShieldAlert} tone="warning" />
        <StatCard label="Total Tokens Monitored" value={data.summary?.total_tokens_used ?? 0} icon={Cpu} />
      </div>

      <div className="two-col">
        <ChartCard title="Active Model & Memory Configuration" subtitle="Live runtime parameters from backend settings">
          <div style={{ display: "grid", gap: 9, fontSize: "0.86rem" }}>
            {Object.entries(data.model_config || {}).map(([k, v]) => (
              <div key={k} style={{ display: "flex", justifyContent: "space-between", borderBottom: "1px solid var(--border)", paddingBottom: 7 }}>
                <span style={{ color: "var(--text-secondary)" }}>{k.replace(/_/g, " ")}</span>
                <code>{String(v)}</code>
              </div>
            ))}
          </div>
        </ChartCard>

        <ChartCard title="Top Recurring Issue Categories" subtitle="Observed across real support threads">
          {data.most_frequent_categories?.length ? (
            <div style={{ display: "grid", gap: 8 }}>
              {data.most_frequent_categories.map((c) => (
                <div key={c.category} style={{ display: "flex", justifyContent: "space-between", fontSize: "0.86rem", padding: "7px 10px", borderRadius: 8, background: "var(--bg)" }}>
                  <strong style={{ textTransform: "capitalize" }}>{c.category.replace(/_/g, " ")}</strong>
                  <span className="tabular">{c.count} issues ({c.unresolved_count} unresolved)</span>
                </div>
              ))}
            </div>
          ) : (
            <EmptyState title="No categories observed yet" />
          )}
        </ChartCard>
      </div>

      <ChartCard title="AI Response Telemetry History" subtitle="Recent AI turns with confidence, reflection usage, blocked failures, and token cost">
        {data.ai_response_history?.length ? (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Customer</th>
                  <th>Category</th>
                  <th>Recommended Action</th>
                  <th>Confidence</th>
                  <th>Reflection</th>
                  <th>Blocked Steps</th>
                  <th>Tokens</th>
                </tr>
              </thead>
              <tbody>
                {data.ai_response_history.map((r) => (
                  <tr key={r.id}>
                    <td><strong>{r.customer_name}</strong></td>
                    <td>{r.issue_category?.replace(/_/g, " ")}</td>
                    <td style={{ maxWidth: 280 }}>{r.recommended_action}</td>
                    <td><span className="badge badge-accent">{r.confidence}</span></td>
                    <td><span className={`badge ${r.used_reflection ? "badge-accent" : "badge-neutral"}`}>{r.used_reflection ? "Yes" : "No"}</span></td>
                    <td className="tabular">{r.blocked_failed_count}</td>
                    <td className="tabular">{r.token_usage?.total_tokens || 0}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <EmptyState icon={Cpu} title="No AI responses logged yet" />
        )}
      </ChartCard>
    </div>
  );
}
