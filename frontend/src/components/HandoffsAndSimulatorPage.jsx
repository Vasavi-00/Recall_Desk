import React, { useEffect, useState } from "react";
import { UserCheck, Sparkles, AlertTriangle, CheckCircle2, ArrowRight, RefreshCw, ShieldAlert } from "lucide-react";
import { api } from "../api/client";
import { useRealtime } from "../context/RealtimeContext";
import { useToast } from "../context/ToastContext";

export default function HandoffsAndSimulatorPage({ onOpenConversation }) {
  const [escalations, setEscalations] = useState([]);
  const [customers, setCustomers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [simCustomerId, setSimCustomerId] = useState("");
  const [simIssueText, setSimIssueText] = useState("");
  const [simLoading, setSimLoading] = useState(false);
  const [simResult, setSimResult] = useState(null);
  const [agentName, setAgentName] = useState("Senior Support Specialist");
  const { subscribe } = useRealtime();
  const { addToast } = useToast();

  const load = async () => {
    setLoading(true);
    try {
      const [escRes, custRes] = await Promise.all([
        api.listEscalations(),
        api.listCustomers({ status: "active", limit: 100 }),
      ]);
      setEscalations(escRes.items || escRes.escalations || []);
      const custList = custRes.items || custRes.customers || [];
      setCustomers(custList);
      if (!simCustomerId && custList.length > 0) {
        setSimCustomerId(custList[0].customer_id);
      }
    } catch (err) {
      addToast(err.message || "Failed to load escalation queue", "error");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  useEffect(() => {
    return subscribe((evt) => {
      if (evt.type === "escalation.created" || evt.type === "agent.connected") {
        load();
      }
    });
  }, [subscribe]);

  const handleUpdateStatus = async (escId, status) => {
    try {
      await api.updateEscalation(escId, { status, agent_name: agentName });
      addToast(
        status === "AGENT_CONNECTED" ? "Agent connected to conversation" : `Status updated to ${status}`,
        "success"
      );
      await load();
    } catch (err) {
      addToast(err.message || "Failed to update escalation", "error");
    }
  };

  const handleSimulate = async (e) => {
    e.preventDefault();
    if (!simCustomerId || !simIssueText.trim()) return;
    setSimLoading(true);
    try {
      const res = await api.simulateActions({ customerId: simCustomerId, issueText: simIssueText.trim() });
      setSimResult(res);
    } catch (err) {
      addToast(err.message || "Simulation failed", "error");
    } finally {
      setSimLoading(false);
    }
  };

  const statusBadge = (status) => {
    if (status === "RESOLVED") return "badge-success";
    if (status === "AGENT_CONNECTED" || status === "IN_REVIEW") return "badge-warning";
    return "badge-error";
  };

  return (
    <div className="stack-lg">
      <div className="page-actions-bar">
        <div>
          <h2 className="section-title">Human Handoffs &amp; What-If Resolution Simulator</h2>
          <p className="muted">
            Inspect full Handoff DNA packets when customers escalate and test counterfactual troubleshooting actions before advising.
          </p>
        </div>
        <button type="button" className="btn-secondary" onClick={load}>
          <RefreshCw size={14} /> Refresh Queue
        </button>
      </div>

      <div className="grid-2-col">
        <div className="card">
          <div className="card-header">
            <div className="row-center">
              <UserCheck size={16} />
              <span>Human Escalation Queue ({escalations.length})</span>
            </div>
            <input
              type="text"
              className="input-compact"
              value={agentName}
              onChange={(e) => setAgentName(e.target.value)}
              placeholder="Agent display name"
              style={{ maxWidth: 200 }}
            />
          </div>

          {loading ? (
            <div className="empty-state">Loading escalation queue...</div>
          ) : escalations.length === 0 ? (
            <div className="empty-state">No active human escalations right now.</div>
          ) : (
            <div className="stack-md">
              {escalations.map((esc) => {
                const pkg = esc.handoff_package || {};
                const escId = esc.id || esc.escalation_id;
                const failedList = pkg.confirmed_outcomes?.failed || [];
                const nextRec = pkg.recommended_next_step;
                return (
                  <div key={escId} className="subcard">
                    <div className="row-between">
                      <div>
                        <strong>{esc.customer_name || esc.customer_id}</strong>
                        <span className="muted"> &middot; {esc.priority || "normal"}</span>
                        {esc.assigned_agent_name && (
                          <span className="muted"> &middot; Assigned: {esc.assigned_agent_name}</span>
                        )}
                      </div>
                      <span className={`badge ${statusBadge(esc.status)}`}>{esc.status}</span>
                    </div>
                    <p className="text-sm" style={{ marginTop: 6 }}>{esc.reason}</p>
                    {pkg.conversation_summary && (
                      <div className="subcard-muted" style={{ marginTop: 8 }}>
                        <div className="text-xs muted">HANDOFF DNA BRIEF</div>
                        <div className="text-sm">{pkg.conversation_summary}</div>
                        {failedList.length > 0 && (
                          <div className="text-xs" style={{ marginTop: 6 }}>
                            <strong>Do NOT repeat:</strong> {failedList.join("; ")}
                          </div>
                        )}
                        {nextRec?.recommended_action && (
                          <div className="text-xs muted" style={{ marginTop: 4 }}>
                            <strong>Recommended next:</strong> {nextRec.recommended_action}
                          </div>
                        )}
                      </div>
                    )}
                    <div className="row-wrap" style={{ marginTop: 10, gap: 8 }}>
                      {esc.status !== "AGENT_CONNECTED" && esc.status !== "RESOLVED" && (
                        <button
                          type="button"
                          className="btn-primary btn-sm"
                          onClick={() => handleUpdateStatus(escId, "AGENT_CONNECTED")}
                        >
                          <UserCheck size={13} /> Join Case
                        </button>
                      )}
                      {esc.status !== "RESOLVED" && (
                        <button
                          type="button"
                          className="btn-secondary btn-sm"
                          onClick={() => handleUpdateStatus(escId, "RESOLVED")}
                        >
                          <CheckCircle2 size={13} /> Mark Resolved
                        </button>
                      )}
                      {esc.conversation_id && onOpenConversation && (
                        <button
                          type="button"
                          className="btn-ghost btn-sm"
                          onClick={() => onOpenConversation(esc.conversation_id, esc.customer_id)}
                        >
                          Open Chat <ArrowRight size={13} />
                        </button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-header">
            <div className="row-center">
              <Sparkles size={16} />
              <span>What-If Resolution Simulator</span>
            </div>
          </div>
          <form onSubmit={handleSimulate} className="stack-md">
            <div>
              <label className="label-sm">Customer</label>
              <select
                className="input-full"
                value={simCustomerId}
                onChange={(e) => setSimCustomerId(e.target.value)}
              >
                {customers.map((c) => (
                  <option key={c.customer_id} value={c.customer_id}>
                    {c.full_name || c.name || c.customer_id} ({c.customer_id})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="label-sm">Hypothetical Customer Symptom / Scenario</label>
              <textarea
                className="input-full"
                rows={3}
                value={simIssueText}
                onChange={(e) => setSimIssueText(e.target.value)}
                placeholder="e.g., My app keeps crashing on startup after yesterday's patch even after clearing cache..."
              />
            </div>
            <button type="submit" className="btn-primary" disabled={simLoading || !simIssueText.trim()}>
              {simLoading ? "Simulating..." : "Run Counterfactual Simulation"}
            </button>
          </form>

          {simResult && (
            <div className="stack-md" style={{ marginTop: 16 }}>
              <div className="subcard-muted">
                <div className="row-between">
                  <span className="text-xs muted">
                    ISSUE: {simResult.fingerprint?.primary_issue?.replace(/_/g, " ") || simResult.query}
                  </span>
                  <span className="badge badge-accent">{simResult.fingerprint?.issue_category || "general"}</span>
                </div>
                {simResult.note && (
                  <div className="text-xs muted" style={{ marginTop: 6 }}>
                    {simResult.note}
                  </div>
                )}
              </div>
              <div className="stack-sm">
                {(simResult.simulations || []).map((opt, idx) => (
                  <div key={opt.action_id || idx} className="subcard">
                    <div className="row-between">
                      <strong>{opt.action}</strong>
                      <span className={`badge ${opt.blocked_by_history ? "badge-error" : "badge-success"}`}>
                        {opt.blocked_by_history
                          ? "BLOCKED"
                          : `Value ${Math.round((opt.expected_diagnostic_value || 0) * 100)}%`}
                      </span>
                    </div>
                    <div className="text-xs muted" style={{ marginTop: 4 }}>
                      Risk: {opt.risk_level} &middot; Customer effort: {opt.customer_effort} &middot; Similar cases: {opt.similar_cases_count ?? 0}
                    </div>
                    <p className="text-sm" style={{ marginTop: 6 }}>{opt.why_considered}</p>
                    {Array.isArray(opt.historical_evidence) && opt.historical_evidence.length > 0 && (
                      <div className="text-xs muted" style={{ marginTop: 4 }}>
                        Evidence: {opt.historical_evidence.join(" • ")}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
