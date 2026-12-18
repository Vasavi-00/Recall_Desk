import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Brain,
  CheckCircle2,
  Clock,
  Dna,
  GitBranch,
  Lightbulb,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  XCircle,
} from "lucide-react";
import { api } from "../api/client";
import { useAuth } from "../context/AuthContext";
import { useToast } from "../context/ToastContext";
import { EmptyState, LoadingSkeleton, OutcomeBadge } from "./ui/Primitives";

const OUTCOME_LABELS = {
  suggested: { label: "AI Suggested", cls: "badge-neutral" },
  attempted: { label: "Attempted", cls: "badge-accent" },
  failed: { label: "Failed", cls: "badge-error" },
  partially_successful: { label: "Partially Worked", cls: "badge-warning" },
  temporarily_successful: { label: "Temporary Fix (Relapsed)", cls: "badge-warning" },
  confirmed_successful: { label: "Confirmed Resolved", cls: "badge-success" },
  unknown: { label: "Unknown", cls: "badge-neutral" },
  superseded: { label: "Superseded", cls: "badge-neutral" },
};

const RELATION_LABELS = {
  NEW_ISSUE: { label: "New Issue", cls: "badge-neutral" },
  RELATED_ISSUE: { label: "Related Incident", cls: "badge-accent" },
  RECURRING_ISSUE: { label: "Recurring Issue", cls: "badge-warning" },
  RESOLVED_ISSUE_RETURNED: { label: "Resolved Issue Returned", cls: "badge-error" },
  UNRESOLVED_EXISTING_ISSUE: { label: "Ongoing Unresolved", cls: "badge-warning" },
};

function RiskBadge({ level }) {
  const cls = level === "high" ? "badge-error" : level === "medium" ? "badge-warning" : "badge-success";
  return <span className={`badge ${cls}`} style={{ textTransform: "capitalize" }}>Risk: {level || "low"}</span>;
}

export function ResolutionDnaDashboard({ initialCustomerId = null, onOpenConversation }) {
  const { user, isAdmin } = useAuth();
  const { addToast } = useToast();

  const [customers, setCustomers] = useState([]);
  const [selectedCustomerId, setSelectedCustomerId] = useState(initialCustomerId || user?.customer_id || "");
  const [dna, setDna] = useState(null);
  const [loading, setLoading] = useState(true);
  const [reflecting, setReflecting] = useState(false);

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

  const loadDna = useCallback(
    async (withReflect = false) => {
      if (isAdmin && !selectedCustomerId) return;
      if (withReflect) setReflecting(true);
      else setLoading(true);
      try {
        const res = isAdmin
          ? await api.getCustomerResolutionDna(selectedCustomerId, withReflect)
          : await api.getMyResolutionDna(withReflect);
        setDna(res);
        if (withReflect) addToast("Resolution DNA refreshed with reflection", "success");
      } catch (err) {
        addToast(err.message || "Failed to load Resolution DNA", "error");
      } finally {
        setLoading(false);
        setReflecting(false);
      }
    },
    [isAdmin, selectedCustomerId, addToast]
  );

  useEffect(() => {
    loadDna(false);
  }, [loadDna]);

  const patterns = dna?.patterns || {};
  const nba = dna?.next_best_action;
  const metrics = dna?.metrics || {};

  return (
    <div style={{ maxWidth: 1280, width: "100%", margin: "0 auto", display: "flex", flexDirection: "column", gap: 16 }}>
      {/* Top Bar */}
      <div className="card memory-control-bar">
        <div className="memory-bar-left">
          {isAdmin ? (
            <select
              className="select memory-control"
              style={{ minWidth: 0, width: "100%", maxWidth: 260 }}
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
            dna && (
              <div className="memory-identity-pill">
                <Dna size={14} color="var(--accent)" />
                <span>{dna.customer_name}</span>
                <code>{dna.bank_id}</code>
              </div>
            )
          )}
          <span style={{ fontSize: "0.82rem", color: "var(--text-secondary)" }}>
            Every failure teaches RecallDesk what to do next.
          </span>
        </div>

        <div className="memory-bar-right">
          {dna && (
            <span className={`badge ${dna.memory_available ? "badge-success" : "badge-warning"}`}>
              {dna.memory_available ? "Hindsight + DB Synced" : "DB Fallback Mode"}
            </span>
          )}
          <button type="button" className="btn btn-primary btn-sm" style={{ height: 36 }} disabled={reflecting} onClick={() => loadDna(true)}>
            <RefreshCw size={13} className={reflecting ? "spin" : ""} /> {reflecting ? "Analyzing..." : "Analyze & Reflect"}
          </button>
        </div>
      </div>

      {loading ? (
        <LoadingSkeleton rows={4} height={90} />
      ) : !dna ? (
        <EmptyState icon={Dna} title="No Resolution DNA yet" description="Start a support conversation to build issue fingerprints and troubleshooting history." />
      ) : (
        <>
          {/* Metrics Strip */}
          <div className="kpi-grid-4">
            <div className="card" style={{ padding: "14px 16px" }}>
              <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--text-secondary)" }}>Tracked Issues</div>
              <div className="tabular" style={{ fontSize: "1.45rem", fontWeight: 700, marginTop: 4 }}>{metrics.total_issues ?? 0}</div>
            </div>
            <div className="card" style={{ padding: "14px 16px" }}>
              <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--text-secondary)" }}>Failed Solutions Blocked</div>
              <div className="tabular" style={{ fontSize: "1.45rem", fontWeight: 700, marginTop: 4, color: "var(--error)" }}>{metrics.failed_count ?? 0}</div>
            </div>
            <div className="card" style={{ padding: "14px 16px" }}>
              <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--text-secondary)" }}>Temporary Relapses</div>
              <div className="tabular" style={{ fontSize: "1.45rem", fontWeight: 700, marginTop: 4, color: "var(--warning)" }}>{metrics.temporary_success_count ?? 0}</div>
            </div>
            <div className="card" style={{ padding: "14px 16px" }}>
              <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--text-secondary)" }}>Confirmed Resolutions</div>
              <div className="tabular" style={{ fontSize: "1.45rem", fontWeight: 700, marginTop: 4, color: "var(--success)" }}>{metrics.confirmed_success_count ?? 0}</div>
            </div>
          </div>

          {/* D. Next-Best Action Recommendation */}
          {nba && (
            <div className="card" style={{ padding: 20, borderColor: nba.requires_confirmation ? "var(--warning-border)" : "var(--accent-border)", background: "var(--surface-panel)" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", flexWrap: "wrap", gap: 10 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <Sparkles size={16} color="var(--accent)" />
                  <h3 style={{ fontSize: "1.02rem" }}>Next-Best Action Recommendation</h3>
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <RiskBadge level={nba.risk_level} />
                  <span className="badge badge-accent tabular">Confidence: {Math.round((nba.confidence || 0) * 100)}%</span>
                  {nba.requires_confirmation && (
                    <span className="badge badge-warning">
                      <AlertTriangle size={12} /> Human Approval Required
                    </span>
                  )}
                </div>
              </div>

              <div style={{ marginTop: 12, fontSize: "1rem", fontWeight: 700, color: "var(--text)" }}>
                {nba.recommended_action}
              </div>
              <p style={{ marginTop: 5, fontSize: "0.86rem", color: "var(--text-secondary)" }}>{nba.reason}</p>

              {nba.risk_warning && (
                <div style={{ marginTop: 10, padding: "9px 12px", borderRadius: 8, background: "var(--warning-light)", border: "1px solid var(--warning-border)", fontSize: "0.82rem", color: "#8A530B" }}>
                  <strong>Safety Warning:</strong> {nba.risk_warning}
                </div>
              )}

              <div className="two-col" style={{ marginTop: 14, gap: 14 }}>
                <div style={{ padding: 12, borderRadius: 10, background: "var(--surface)", border: "1px solid var(--border)" }}>
                  <div className="memory-meta-label">Expected Diagnostic Information</div>
                  <div style={{ fontSize: "0.83rem", marginTop: 4 }}>{nba.expected_information}</div>
                </div>
                <div style={{ padding: 12, borderRadius: 10, background: "var(--surface)", border: "1px solid var(--border)" }}>
                  <div className="memory-meta-label">Supporting Historical Evidence</div>
                  <ul style={{ margin: "4px 0 0", paddingLeft: 16, fontSize: "0.82rem", color: "var(--text-secondary)", display: "grid", gap: 2 }}>
                    {(nba.supporting_evidence || []).map((ev, i) => (
                      <li key={i}>{ev}</li>
                    ))}
                  </ul>
                </div>
              </div>
            </div>
          )}

          <div className="two-col" style={{ alignItems: "start" }}>
            {/* A. Issue History */}
            <div className="card" style={{ padding: 18 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
                <h3 style={{ fontSize: "0.98rem", display: "flex", alignItems: "center", gap: 7 }}>
                  <Clock size={15} color="var(--accent)" /> Issue History &amp; Fingerprints
                </h3>
                <span className="badge badge-neutral tabular">{dna.issue_history.length}</span>
              </div>
              {dna.issue_history.length === 0 ? (
                <EmptyState icon={Clock} title="No issues logged" description="Issues appear as conversations start." />
              ) : (
                <div style={{ display: "grid", gap: 10 }}>
                  {dna.issue_history.map((iss) => (
                    <div
                      key={iss.issue_id}
                      style={{
                        padding: 12,
                        borderRadius: 10,
                        border: "1px solid var(--border)",
                        background: "var(--bg)",
                        cursor: onOpenConversation ? "pointer" : "default",
                      }}
                      onClick={() => onOpenConversation && onOpenConversation(iss.conversation_id)}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                        <strong style={{ fontSize: "0.87rem" }}>{iss.title}</strong>
                        <OutcomeBadge status={iss.status} />
                      </div>
                      <div style={{ display: "flex", flexWrap: "wrap", gap: 10, marginTop: 6, fontSize: "0.75rem", color: "var(--text-secondary)" }}>
                        <span>Occurrences: <strong>{iss.occurrence_count}</strong></span>
                        <span>First: <span className="tabular">{new Date(iss.first_reported_at).toLocaleDateString()}</span></span>
                        <span>Last: <span className="tabular">{new Date(iss.last_occurrence_at).toLocaleDateString()}</span></span>
                      </div>
                      {iss.fingerprint && (
                        <div style={{ display: "flex", flexWrap: "wrap", gap: 5, marginTop: 7 }}>
                          <span className="badge badge-neutral" style={{ fontSize: "0.69rem" }}>{iss.fingerprint.issue_category}</span>
                          {iss.fingerprint.symptoms.map((s) => (
                            <span key={s} className="badge badge-accent" style={{ fontSize: "0.69rem" }}>{s}</span>
                          ))}
                          {iss.fingerprint.trigger_condition && (
                            <span className="badge badge-neutral" style={{ fontSize: "0.69rem" }}>trigger: {iss.fingerprint.trigger_condition}</span>
                          )}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* C. Resolution Insights */}
            <div className="card" style={{ padding: 18 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
                <h3 style={{ fontSize: "0.98rem", display: "flex", alignItems: "center", gap: 7 }}>
                  <Brain size={15} color="var(--accent)" /> Resolution Insights
                </h3>
                <span className="badge badge-neutral">Facts vs Hypotheses</span>
              </div>

              <div style={{ display: "grid", gap: 10 }}>
                <div style={{ padding: 11, borderRadius: 9, background: "var(--success-light)", border: "1px solid var(--success-border)" }}>
                  <div style={{ fontSize: "0.74rem", fontWeight: 700, color: "var(--success)", display: "flex", alignItems: "center", gap: 5 }}>
                    <CheckCircle2 size={13} /> CONFIRMED SUCCESSFUL ({patterns.confirmed_successful_solutions?.length || 0})
                  </div>
                  {(patterns.confirmed_successful_solutions || []).length > 0 ? (
                    <ul style={{ margin: "5px 0 0", paddingLeft: 16, fontSize: "0.8rem" }}>
                      {patterns.confirmed_successful_solutions.map((s, i) => <li key={i}>{s}</li>)}
                    </ul>
                  ) : <p style={{ fontSize: "0.79rem", color: "var(--text-secondary)", marginTop: 4 }}>None confirmed yet.</p>}
                </div>

                <div style={{ padding: 11, borderRadius: 9, background: "var(--warning-light)", border: "1px solid var(--warning-border)" }}>
                  <div style={{ fontSize: "0.74rem", fontWeight: 700, color: "#925D11", display: "flex", alignItems: "center", gap: 5 }}>
                    <AlertTriangle size={13} /> TEMPORARY FIXES THAT RELAPSED ({patterns.temporary_solutions?.length || 0})
                  </div>
                  {(patterns.temporary_solutions || []).length > 0 ? (
                    <ul style={{ margin: "5px 0 0", paddingLeft: 16, fontSize: "0.8rem" }}>
                      {patterns.temporary_solutions.map((s, i) => <li key={i}>{s}</li>)}
                    </ul>
                  ) : <p style={{ fontSize: "0.79rem", color: "var(--text-secondary)", marginTop: 4 }}>None detected.</p>}
                </div>

                <div style={{ padding: 11, borderRadius: 9, background: "var(--error-light)", border: "1px solid var(--error-border)" }}>
                  <div style={{ fontSize: "0.74rem", fontWeight: 700, color: "var(--error)", display: "flex", alignItems: "center", gap: 5 }}>
                    <XCircle size={13} /> CONFIRMED FAILED SOLUTIONS ({patterns.repeated_failed_solutions?.length || 0})
                  </div>
                  {(patterns.repeated_failed_solutions || []).length > 0 ? (
                    <ul style={{ margin: "5px 0 0", paddingLeft: 16, fontSize: "0.8rem" }}>
                      {patterns.repeated_failed_solutions.map((s, i) => <li key={i}>{s}</li>)}
                    </ul>
                  ) : <p style={{ fontSize: "0.79rem", color: "var(--text-secondary)", marginTop: 4 }}>None recorded.</p>}
                </div>

                {((patterns.confirmed_facts || []).length > 0 || (patterns.supported_patterns || []).length > 0 || (patterns.hypotheses || []).length > 0) && (
                  <div style={{ padding: 11, borderRadius: 9, background: "var(--bg)", border: "1px solid var(--border)", display: "grid", gap: 6 }}>
                    <div style={{ fontSize: "0.74rem", fontWeight: 700, color: "var(--text-secondary)" }}>DETECTED PATTERNS &amp; HYPOTHESES</div>
                    {(patterns.confirmed_facts || []).map((p, i) => (
                      <div key={`cf_${i}`} style={{ fontSize: "0.8rem", display: "flex", alignItems: "center", gap: 6 }}>
                        <ShieldCheck size={13} color="var(--success)" />
                        <span><strong>Confirmed Fact:</strong> {p.summary}</span>
                      </div>
                    ))}
                    {(patterns.supported_patterns || []).map((p, i) => (
                      <div key={`sp_${i}`} style={{ fontSize: "0.8rem", display: "flex", alignItems: "center", gap: 6 }}>
                        <Sparkles size={13} color="var(--accent)" />
                        <span><strong>Supported Pattern:</strong> {p.summary}</span>
                      </div>
                    ))}
                    {(patterns.hypotheses || []).map((p, i) => (
                      <div key={`hy_${i}`} style={{ fontSize: "0.8rem", display: "flex", alignItems: "center", gap: 6 }}>
                        <Lightbulb size={13} color="var(--warning)" />
                        <span><strong>Hypothesis (Unverified):</strong> {p.summary}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </div>

          <div className="two-col" style={{ alignItems: "start" }}>
            {/* B. Troubleshooting Timeline */}
            <div className="card" style={{ padding: 18 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
                <h3 style={{ fontSize: "0.98rem" }}>Troubleshooting Timeline</h3>
                <span className="badge badge-neutral tabular">{dna.troubleshooting_timeline.length} attempts</span>
              </div>
              {dna.troubleshooting_timeline.length === 0 ? (
                <EmptyState icon={ShieldAlert} title="No troubleshooting attempts yet" description="Every AI recommendation and verified customer outcome is logged here." />
              ) : (
                <div style={{ display: "grid", gap: 9 }}>
                  {dna.troubleshooting_timeline.map((att) => {
                    const meta = OUTCOME_LABELS[att.outcome_state] || OUTCOME_LABELS.unknown;
                    return (
                      <div key={att.id} style={{ padding: 12, borderRadius: 10, border: "1px solid var(--border)", background: "var(--bg)" }}>
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 6 }}>
                          <span className="tabular" style={{ fontSize: "0.73rem", color: "var(--text-secondary)" }}>
                            {new Date(att.created_at).toLocaleString()}
                          </span>
                          <div style={{ display: "flex", gap: 6 }}>
                            {att.issue_returned && <span className="badge badge-warning">Issue Returned</span>}
                            <span className={`badge ${meta.cls}`}>{meta.label}</span>
                          </div>
                        </div>
                        <div style={{ fontWeight: 600, fontSize: "0.86rem", marginTop: 6 }}>{att.proposed_solution}</div>
                        {att.customer_feedback && (
                          <div style={{ fontSize: "0.79rem", color: "var(--text-secondary)", marginTop: 4 }}>
                            Customer note: &ldquo;{att.customer_feedback}&rdquo;
                          </div>
                        )}
                        {att.evidence?.length > 0 && (
                          <div style={{ fontSize: "0.75rem", color: "var(--text-muted)", marginTop: 4 }}>
                            Evidence: {att.evidence.slice(0, 2).join(" • ")}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            {/* E. Issue Relationships */}
            <div className="card" style={{ padding: 18 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
                <h3 style={{ fontSize: "0.98rem", display: "flex", alignItems: "center", gap: 7 }}>
                  <GitBranch size={15} color="var(--accent)" /> Issue Relationships &amp; Recurrence
                </h3>
                <span className="badge badge-neutral tabular">{dna.issue_relationships.length}</span>
              </div>
              {dna.issue_relationships.length === 0 ? (
                <EmptyState icon={GitBranch} title="No linked recurrences yet" description="Recurring, relapsed, and related issues will link automatically across tickets." />
              ) : (
                <div style={{ display: "grid", gap: 9 }}>
                  {dna.issue_relationships.map((rel) => {
                    const meta = RELATION_LABELS[rel.classification] || RELATION_LABELS.RELATED_ISSUE;
                    return (
                      <div key={rel.id} style={{ padding: 12, borderRadius: 10, border: "1px solid var(--border)", background: "var(--bg)" }}>
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                          <span className={`badge ${meta.cls}`}>{meta.label}</span>
                          <span className="tabular" style={{ fontSize: "0.74rem", fontWeight: 600, color: "var(--text-secondary)" }}>
                            Confidence: {Math.round((rel.confidence || 0) * 100)}%
                          </span>
                        </div>
                        <div style={{ fontSize: "0.84rem", fontWeight: 600, marginTop: 6 }}>
                          {rel.source_title || rel.source_issue_id}
                        </div>
                        <div style={{ fontSize: "0.78rem", color: "var(--text-secondary)", marginTop: 2 }}>
                          Linked to prior ticket: {rel.target_title || rel.target_issue_id}
                        </div>
                        {rel.evidence?.length > 0 && (
                          <div style={{ fontSize: "0.75rem", color: "var(--text-muted)", marginTop: 4 }}>
                            {rel.evidence.slice(0, 2).join(" • ")}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
