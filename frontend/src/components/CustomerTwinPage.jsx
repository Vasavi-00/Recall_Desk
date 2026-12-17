import React, { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Cpu,
  Edit3,
  RefreshCw,
  Shield,
  ShieldCheck,
  UserCheck,
} from "lucide-react";
import { api } from "../api/client";
import { useAuth } from "../context/AuthContext";
import { useRealtime } from "../context/RealtimeContext";
import { useToast } from "../context/ToastContext";
import { EmptyState, LoadingSkeleton, Modal, OutcomeBadge } from "./ui/Primitives";

const TRUTH_BADGE = {
  confirmed: "badge-success",
  customer_reported: "badge-accent",
  system_observed: "badge-accent",
  inferred: "badge-warning",
  unverified: "badge-neutral",
  outdated: "badge-neutral",
  contradicted: "badge-error",
};

export function CustomerTwinPage({ initialCustomerId = null, onOpenConversation }) {
  const { user, isAdmin } = useAuth();
  const { subscribe } = useRealtime();
  const { addToast } = useToast();

  const [customers, setCustomers] = useState([]);
  const [selectedCustomerId, setSelectedCustomerId] = useState(initialCustomerId || user?.customer_id || "");
  const [twin, setTwin] = useState(null);
  const [loading, setLoading] = useState(true);
  const [editFact, setEditFact] = useState(null);
  const [factDraft, setFactDraft] = useState({ subject_key: "", fact_text: "" });
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (initialCustomerId) setSelectedCustomerId(initialCustomerId);
  }, [initialCustomerId]);

  useEffect(() => {
    if (!isAdmin) return;
    api
      .listCustomers({ status: "all", limit: 50 })
      .then((res) => {
        const items = res.items || [];
        setCustomers(items);
        if (!selectedCustomerId && items.length > 0) {
          const sarah = items.find((c) => c.bank_id === "customer-sarah-lee");
          setSelectedCustomerId((sarah || items[0]).customer_id);
        }
      })
      .catch(() => {});
  }, [isAdmin, selectedCustomerId]);

  const loadTwin = useCallback(async () => {
    if (isAdmin && !selectedCustomerId) return;
    setLoading(true);
    try {
      const res = isAdmin
        ? await api.getCustomerTwin(selectedCustomerId)
        : await api.getMyTwin();
      setTwin(res);
    } catch (err) {
      addToast(err.message || "Failed to load Customer Digital Twin", "error");
    } finally {
      setLoading(false);
    }
  }, [isAdmin, selectedCustomerId, addToast]);

  useEffect(() => {
    loadTwin();
  }, [loadTwin]);

  useEffect(() => {
    return subscribe((ev) => {
      if (["message.completed", "resolution.updated", "promise.created", "promise.updated"].includes(ev.type)) {
        loadTwin();
      }
    });
  }, [subscribe, loadTwin]);

  async function handleSaveFact(e) {
    e.preventDefault();
    const targetId = twin?.customer?.customer_id || selectedCustomerId;
    if (!targetId) return;
    setSaving(true);
    try {
      await api.correctTwinFact(targetId, {
        fact_id: editFact?.id || null,
        subject_key: factDraft.subject_key,
        fact_text: factDraft.fact_text,
      });
      addToast("Customer truth record verified and updated", "success");
      setEditFact(null);
      loadTwin();
    } catch (err) {
      addToast(err.message || "Failed to update fact", "error");
    } finally {
      setSaving(false);
    }
  }

  const effort = twin?.effort_shield || {};
  const cust = twin?.customer || {};

  return (
    <div style={{ maxWidth: 1280, width: "100%", margin: "0 auto", display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="card memory-control-bar">
        <div className="memory-bar-left">
          {isAdmin ? (
            <select
              className="select memory-control"
              style={{ minWidth: 0, width: "100%", maxWidth: 280 }}
              value={selectedCustomerId}
              onChange={(e) => setSelectedCustomerId(e.target.value)}
            >
              {customers.map((c) => (
                <option key={c.customer_id} value={c.customer_id}>
                  {c.full_name} ({c.bank_id})
                </option>
              ))}
            </select>
          ) : (
            twin && (
              <div className="memory-identity-pill">
                <UserCheck size={14} color="var(--accent)" />
                <span>{cust.full_name}</span>
                <code>{cust.bank_id}</code>
              </div>
            )
          )}
          <span style={{ fontSize: "0.82rem", color: "var(--text-secondary)" }}>
            Evidence-based live profile, environment truth provenance &amp; effort tracking
          </span>
        </div>

        <div className="memory-bar-right">
          {isAdmin && twin && (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => {
                setEditFact({});
                setFactDraft({ subject_key: "environment.os", fact_text: "" });
              }}
            >
              <Edit3 size={13} /> Add / Correct Fact
            </button>
          )}
          <button type="button" className="btn btn-primary btn-sm" onClick={loadTwin}>
            <RefreshCw size={13} /> Refresh Twin
          </button>
        </div>
      </div>

      {loading ? (
        <LoadingSkeleton rows={4} height={88} />
      ) : !twin ? (
        <EmptyState icon={UserCheck} title="No Digital Twin available" description="Select or sign in as a customer." />
      ) : (
        <>
          {/* Effort Shield & Frustration Debt Predictor */}
          <div className="kpi-grid-4">
            <div className="card" style={{ padding: "14px 16px" }}>
              <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--text-secondary)", display: "flex", justifyContent: "space-between" }}>
                <span>Effort Shield Score</span>
                <Shield size={14} color="var(--accent)" />
              </div>
              <div className="tabular" style={{ fontSize: "1.45rem", fontWeight: 700, marginTop: 4 }}>{effort.effort_score ?? 0} / 100</div>
              <div style={{ fontSize: "0.73rem", color: "var(--text-muted)" }}>{effort.total_contacts ?? 0} messages • {effort.completed_steps_count ?? 0} steps logged</div>
            </div>

            <div className="card" style={{ padding: "14px 16px" }}>
              <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--text-secondary)", display: "flex", justifyContent: "space-between" }}>
                <span>Support Priority Debt</span>
                <Activity size={14} color={effort.priority_tier === "urgent" ? "var(--error)" : "var(--warning)"} />
              </div>
              <div className="tabular" style={{ fontSize: "1.45rem", fontWeight: 700, marginTop: 4 }}>{effort.frustration_debt_score ?? 0} / 100</div>
              <div style={{ fontSize: "0.73rem", textTransform: "capitalize" }}>Tier: <strong>{effort.priority_tier || "standard"}</strong></div>
            </div>

            <div className="card" style={{ padding: "14px 16px" }}>
              <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--text-secondary)" }}>Failed / Relapsed Steps</div>
              <div className="tabular" style={{ fontSize: "1.45rem", fontWeight: 700, marginTop: 4, color: "var(--error)" }}>
                {(effort.failed_attempts_count ?? 0) + (effort.relapsed_attempts_count ?? 0)}
              </div>
              <div style={{ fontSize: "0.73rem", color: "var(--text-muted)" }}>Automatically excluded from suggestions</div>
            </div>

            <div className="card" style={{ padding: "14px 16px" }}>
              <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--text-secondary)" }}>Pending Commitments</div>
              <div className="tabular" style={{ fontSize: "1.45rem", fontWeight: 700, marginTop: 4 }}>
                {twin.pending_promises?.length ?? 0}
              </div>
              <div style={{ fontSize: "0.73rem", color: "var(--text-muted)" }}>{effort.overdue_promises_count ?? 0} overdue</div>
            </div>
          </div>

          <div className="two-col" style={{ alignItems: "start" }}>
            {/* Environment & Effort Guard */}
            <div className="card" style={{ padding: 18, display: "grid", gap: 14 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <h3 style={{ fontSize: "0.98rem", display: "flex", alignItems: "center", gap: 7 }}>
                  <Cpu size={15} color="var(--accent)" /> Environment &amp; Effort Shield
                </h3>
                <span className="badge badge-neutral" style={{ textTransform: "capitalize" }}>{cust.tier} tier</span>
              </div>

              <div className="memory-meta-grid">
                {Object.keys(twin.environment || {}).length > 0 ? (
                  Object.entries(twin.environment).map(([k, v]) => (
                    <div key={k}>
                      <span className="memory-meta-label">{k}</span>
                      <span className="memory-meta-val">{v}</span>
                    </div>
                  ))
                ) : (
                  <div style={{ gridColumn: "1 / -1", fontSize: "0.82rem", color: "var(--text-secondary)" }}>
                    No technical environment captured yet.
                  </div>
                )}
              </div>

              {(effort.avoid_repeating_steps || []).length > 0 && (
                <div style={{ padding: 11, borderRadius: 9, background: "var(--error-light)", border: "1px solid var(--error-border)" }}>
                  <div style={{ fontSize: "0.73rem", fontWeight: 700, color: "var(--error)" }}>EFFORT SHIELD — STEPS PROTECTED FROM REPETITION</div>
                  <ul style={{ margin: "5px 0 0", paddingLeft: 16, fontSize: "0.8rem" }}>
                    {effort.avoid_repeating_steps.map((s, i) => <li key={i}>{s}</li>)}
                  </ul>
                </div>
              )}

              {(twin.constraints || []).length > 0 && (
                <div>
                  <div className="memory-meta-label" style={{ marginBottom: 6 }}>Operational Constraints</div>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                    {twin.constraints.map((c, i) => (
                      <span key={i} className="badge badge-warning">{c}</span>
                    ))}
                  </div>
                </div>
              )}
            </div>

            {/* Memory Confidence & Truth Engine */}
            <div className="card" style={{ padding: 18, display: "grid", gap: 12 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <h3 style={{ fontSize: "0.98rem", display: "flex", alignItems: "center", gap: 7 }}>
                  <ShieldCheck size={15} color="var(--success)" /> Memory Confidence &amp; Truth Engine
                </h3>
                <span className="badge badge-neutral tabular">{twin.truth_records?.length || 0} facts</span>
              </div>

              {(twin.truth_records || []).length === 0 ? (
                <EmptyState icon={ShieldCheck} title="No provenance records yet" description="Facts reported or verified in conversations appear with timestamps and truth labels." />
              ) : (
                <div style={{ display: "grid", gap: 8 }}>
                  {twin.truth_records.map((rec) => (
                    <div key={rec.id} style={{ padding: 11, borderRadius: 10, border: "1px solid var(--border)", background: "var(--bg)" }}>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                        <code style={{ fontSize: "0.73rem" }}>{rec.subject_key}</code>
                        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                          {rec.is_stale && <span className="badge badge-warning">May be stale</span>}
                          <span className={`badge ${TRUTH_BADGE[rec.truth_status] || "badge-neutral"}`}>
                            {rec.truth_status.replace(/_/g, " ")}
                          </span>
                          {isAdmin && (
                            <button
                              type="button"
                              className="btn btn-ghost btn-sm"
                              style={{ padding: "2px 6px" }}
                              onClick={() => {
                                setEditFact(rec);
                                setFactDraft({ subject_key: rec.subject_key, fact_text: rec.fact_text });
                              }}
                              title="Verify or correct fact"
                            >
                              <Edit3 size={12} />
                            </button>
                          )}
                        </div>
                      </div>
                      <div style={{ fontSize: "0.85rem", fontWeight: 600, marginTop: 5 }}>{rec.fact_text}</div>
                      <div style={{ fontSize: "0.73rem", color: "var(--text-muted)", marginTop: 3 }}>
                        Source: {rec.source} • Confidence: {Math.round((rec.confidence || 0) * 100)}% • Updated: {new Date(rec.updated_at).toLocaleString()}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* Recent Conversations */}
          <div className="card" style={{ padding: 18 }}>
            <h3 style={{ fontSize: "0.98rem", marginBottom: 12 }}>Recent Support Interactions</h3>
            {(twin.recent_conversations || []).length === 0 ? (
              <EmptyState title="No conversations yet" />
            ) : (
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Topic</th>
                      <th>Category</th>
                      <th>Status</th>
                      <th>Updated</th>
                    </tr>
                  </thead>
                  <tbody>
                    {twin.recent_conversations.map((c) => (
                      <tr
                        key={c.id}
                        style={{ cursor: onOpenConversation ? "pointer" : "default" }}
                        onClick={() => onOpenConversation && onOpenConversation(c.id)}
                      >
                        <td><strong>{c.title}</strong></td>
                        <td style={{ textTransform: "capitalize" }}>{c.issue_category?.replace(/_/g, " ")}</td>
                        <td><OutcomeBadge status={c.status} /></td>
                        <td className="tabular" style={{ fontSize: "0.8rem", color: "var(--text-secondary)" }}>{new Date(c.updated_at).toLocaleString()}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}

      <Modal open={Boolean(editFact)} title="Verify or Correct Customer Fact" onClose={() => setEditFact(null)}>
        <form onSubmit={handleSaveFact} style={{ display: "grid", gap: 12 }}>
          <label style={{ display: "grid", gap: 5, fontSize: "0.84rem", fontWeight: 600 }}>
            Subject Key
            <input
              className="input"
              required
              value={factDraft.subject_key}
              onChange={(e) => setFactDraft((p) => ({ ...p, subject_key: e.target.value }))}
              placeholder="e.g., environment.os"
            />
          </label>
          <label style={{ display: "grid", gap: 5, fontSize: "0.84rem", fontWeight: 600 }}>
            Verified Fact Value
            <input
              className="input"
              required
              value={factDraft.fact_text}
              onChange={(e) => setFactDraft((p) => ({ ...p, fact_text: e.target.value }))}
              placeholder="e.g., os: Windows 11"
            />
          </label>
          <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setEditFact(null)}>Cancel</button>
            <button type="submit" className="btn btn-primary btn-sm" disabled={saving}>
              <CheckCircle2 size={14} /> {saving ? "Saving..." : "Save Verified Fact"}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
