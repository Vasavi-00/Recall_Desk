import React, { useCallback, useEffect, useState } from "react";
import { Clock, GitCommit, RefreshCw } from "lucide-react";
import { api } from "../api/client";
import { useAuth } from "../context/AuthContext";
import { useRealtime } from "../context/RealtimeContext";
import { useToast } from "../context/ToastContext";
import { EmptyState, LoadingSkeleton, OutcomeBadge } from "./ui/Primitives";

const STAGES = [
  ["all", "All Events"],
  ["issue_reported", "Issues"],
  ["customer_interaction", "Customer"],
  ["ai_response", "AI Responses"],
  ["troubleshooting_outcome", "Outcomes"],
  ["promise", "Promises"],
  ["escalation_handoff", "Escalations"],
];

export function ResolutionReplayPage({ initialCustomerId = null }) {
  const { user, isAdmin } = useAuth();
  const { subscribe } = useRealtime();
  const { addToast } = useToast();

  const [customers, setCustomers] = useState([]);
  const [selectedCustomerId, setSelectedCustomerId] = useState(initialCustomerId || user?.customer_id || "");
  const [selectedIssueId, setSelectedIssueId] = useState("");
  const [stageFilter, setStageFilter] = useState("all");
  const [replay, setReplay] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!isAdmin) return;
    api.listCustomers({ status: "all", limit: 50 }).then((r) => {
      const items = r.items || [];
      setCustomers(items);
      if (!selectedCustomerId && items.length > 0) {
        const sarah = items.find((c) => c.bank_id === "customer-sarah-lee");
        setSelectedCustomerId((sarah || items[0]).customer_id);
      }
    }).catch(() => {});
  }, [isAdmin, selectedCustomerId]);

  const load = useCallback(async () => {
    if (isAdmin && !selectedCustomerId) return;
    setLoading(true);
    try {
      const res = isAdmin
        ? await api.getCustomerReplay(selectedCustomerId, selectedIssueId)
        : await api.getMyReplay(selectedIssueId);
      setReplay(res);
    } catch (err) {
      addToast(err.message || "Failed to load Resolution Replay", "error");
    } finally {
      setLoading(false);
    }
  }, [isAdmin, selectedCustomerId, selectedIssueId, addToast]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    return subscribe((ev) => {
      if (["message.completed", "resolution.updated", "promise.created", "escalation.created", "agent.connected"].includes(ev.type)) {
        load();
      }
    });
  }, [subscribe, load]);

  const events = (replay?.events || []).filter((e) => stageFilter === "all" || e.stage === stageFilter);

  return (
    <div style={{ maxWidth: 1280, width: "100%", margin: "0 auto", display: "flex", flexDirection: "column", gap: 14 }}>
      <div className="card memory-control-bar">
        <div className="memory-bar-left">
          {isAdmin && (
            <select className="select memory-control" style={{ maxWidth: 230 }} value={selectedCustomerId} onChange={(e) => { setSelectedCustomerId(e.target.value); setSelectedIssueId(""); }}>
              {customers.map((c) => (
                <option key={c.customer_id} value={c.customer_id}>{c.full_name}</option>
              ))}
            </select>
          )}
          <select className="select memory-control" style={{ maxWidth: 280 }} value={selectedIssueId} onChange={(e) => setSelectedIssueId(e.target.value)}>
            <option value="">All Customer Issues</option>
            {(replay?.issues || []).map((i) => (
              <option key={i.id} value={i.id}>{i.title}</option>
            ))}
          </select>
        </div>
        <div className="memory-bar-right">
          <button type="button" className="btn btn-secondary btn-sm" onClick={load}>
            <RefreshCw size={13} /> Refresh Replay
          </button>
        </div>
      </div>

      <div className="memory-filter-strip">
        {STAGES.map(([k, lbl]) => (
          <button key={k} type="button" className={`memory-filter-pill ${stageFilter === k ? "active" : ""}`} onClick={() => setStageFilter(k)}>
            {lbl}
          </button>
        ))}
      </div>

      <div className="card" style={{ padding: 20 }}>
        {loading ? (
          <LoadingSkeleton rows={4} height={68} />
        ) : events.length === 0 ? (
          <EmptyState icon={Clock} title="No replay events yet" description="Every ticket report, troubleshooting suggestion, outcome, promise, and escalation appears chronologically here." />
        ) : (
          <div className="timeline-list">
            {events.map((ev) => (
              <div key={ev.id} className="timeline-node card" style={{ padding: 13 }}>
                <span className="timeline-dot" />
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <span className="tabular" style={{ fontSize: "0.75rem", color: "var(--text-secondary)", fontWeight: 600 }}>
                    {new Date(ev.timestamp).toLocaleString()} • <span style={{ textTransform: "capitalize" }}>{ev.stage.replace(/_/g, " ")}</span>
                  </span>
                  <OutcomeBadge status={ev.outcome} />
                </div>
                <div style={{ fontWeight: 600, fontSize: "0.9rem", marginTop: 6, display: "flex", alignItems: "center", gap: 6 }}>
                  <GitCommit size={14} color="var(--accent)" /> {ev.title}
                </div>
                {ev.detail && <div style={{ fontSize: "0.82rem", color: "var(--text-secondary)", marginTop: 4 }}>{ev.detail}</div>}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
