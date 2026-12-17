import React, { useCallback, useEffect, useState } from "react";
import { AlertCircle, CalendarCheck, CheckCircle2, Clock, Plus, RefreshCw } from "lucide-react";
import { api } from "../api/client";
import { useAuth } from "../context/AuthContext";
import { useRealtime } from "../context/RealtimeContext";
import { useToast } from "../context/ToastContext";
import { EmptyState, LoadingSkeleton, Modal } from "./ui/Primitives";

const PROMISE_BADGE = {
  PENDING: "badge-accent",
  IN_PROGRESS: "badge-warning",
  COMPLETED: "badge-success",
  OVERDUE: "badge-error",
  CANCELLED: "badge-neutral",
};

export function PromiseLedgerPage() {
  const { user, isAdmin } = useAuth();
  const { subscribe } = useRealtime();
  const { addToast } = useToast();

  const [items, setItems] = useState([]);
  const [customers, setCustomers] = useState([]);
  const [statusFilter, setStatusFilter] = useState("ALL");
  const [loading, setLoading] = useState(true);
  const [createOpen, setCreateOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [form, setForm] = useState({
    customer_id: user?.customer_id || "",
    promise_text: "",
    responsible_team: "Customer Support",
    due_at: "",
    confirmed: true,
  });

  useEffect(() => {
    if (!isAdmin) return;
    api.listCustomers({ status: "active", limit: 50 }).then((r) => {
      const list = r.items || [];
      setCustomers(list);
      if (list.length > 0 && !form.customer_id) {
        setForm((p) => ({ ...p, customer_id: list[0].customer_id }));
      }
    }).catch(() => {});
  }, [isAdmin, form.customer_id]);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.listPromises({ status: statusFilter });
      setItems(res.items || []);
    } catch (err) {
      addToast(err.message || "Failed to load Promise Ledger", "error");
    } finally {
      setLoading(false);
    }
  }, [statusFilter, addToast]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    return subscribe((ev) => {
      if (ev.type === "promise.created" || ev.type === "promise.updated") {
        load();
      }
    });
  }, [subscribe, load]);

  async function handleCreate(e) {
    e.preventDefault();
    if (!form.confirmed) {
      addToast("Please confirm commitment recording", "error");
      return;
    }
    setSaving(true);
    try {
      await api.createPromise({
        customer_id: isAdmin ? form.customer_id : user?.customer_id,
        promise_text: form.promise_text,
        responsible_team: form.responsible_team,
        due_at: form.due_at ? `${form.due_at}T23:59:59Z` : null,
        confirmed: true,
      });
      addToast("Commitment recorded in Promise Ledger", "success");
      setCreateOpen(false);
      setForm((p) => ({ ...p, promise_text: "", due_at: "" }));
      load();
    } catch (err) {
      addToast(err.message || "Could not create promise", "error");
    } finally {
      setSaving(false);
    }
  }

  async function handleStatusUpdate(id, nextStatus) {
    try {
      await api.updatePromise(id, { status: nextStatus });
      addToast(`Promise updated to ${nextStatus}`, "success");
      load();
    } catch (err) {
      addToast(err.message || "Failed to update promise", "error");
    }
  }

  const overdueCount = items.filter((i) => i.status === "OVERDUE").length;
  const pendingCount = items.filter((i) => i.status === "PENDING" || i.status === "IN_PROGRESS").length;
  const completedCount = items.filter((i) => i.status === "COMPLETED").length;

  return (
    <div style={{ maxWidth: 1280, width: "100%", margin: "0 auto", display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="kpi-grid-4">
        <div className="card" style={{ padding: "14px 16px" }}>
          <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--text-secondary)" }}>Total Commitments</div>
          <div className="tabular" style={{ fontSize: "1.45rem", fontWeight: 700, marginTop: 4 }}>{items.length}</div>
        </div>
        <div className="card" style={{ padding: "14px 16px" }}>
          <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--text-secondary)" }}>Upcoming / Active</div>
          <div className="tabular" style={{ fontSize: "1.45rem", fontWeight: 700, marginTop: 4, color: "var(--accent)" }}>{pendingCount}</div>
        </div>
        <div className="card" style={{ padding: "14px 16px" }}>
          <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--text-secondary)" }}>Overdue Alerts</div>
          <div className="tabular" style={{ fontSize: "1.45rem", fontWeight: 700, marginTop: 4, color: "var(--error)" }}>{overdueCount}</div>
        </div>
        <div className="card" style={{ padding: "14px 16px" }}>
          <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--text-secondary)" }}>Fulfilled</div>
          <div className="tabular" style={{ fontSize: "1.45rem", fontWeight: 700, marginTop: 4, color: "var(--success)" }}>{completedCount}</div>
        </div>
      </div>

      <div className="card memory-control-bar">
        <div className="memory-filter-strip">
          {["ALL", "PENDING", "IN_PROGRESS", "OVERDUE", "COMPLETED", "CANCELLED"].map((s) => (
            <button
              key={s}
              type="button"
              className={`memory-filter-pill ${statusFilter === s ? "active" : ""}`}
              onClick={() => setStatusFilter(s)}
            >
              {s.replace(/_/g, " ")}
            </button>
          ))}
        </div>
        <div className="memory-bar-right">
          <button type="button" className="btn btn-secondary btn-sm" onClick={load}>
            <RefreshCw size={13} /> Refresh
          </button>
          <button type="button" className="btn btn-primary btn-sm" onClick={() => setCreateOpen(true)}>
            <Plus size={14} /> Record Confirmed Promise
          </button>
        </div>
      </div>

      <div className="card" style={{ overflow: "hidden" }}>
        {loading ? (
          <div style={{ padding: 16 }}><LoadingSkeleton rows={4} height={54} /></div>
        ) : items.length === 0 ? (
          <EmptyState icon={CalendarCheck} title="No promises recorded" description="Explicit support commitments and callback schedules appear here." />
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Commitment</th>
                  <th>Customer</th>
                  <th>Responsible Team</th>
                  <th>Due Date</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {items.map((p) => (
                  <tr key={p.id}>
                    <td style={{ maxWidth: 320 }}>
                      <strong>{p.promise_text}</strong>
                      {p.fulfillment_evidence && (
                        <div style={{ fontSize: "0.76rem", color: "var(--text-secondary)", marginTop: 2 }}>
                          Evidence: {p.fulfillment_evidence}
                        </div>
                      )}
                    </td>
                    <td>{p.customer_name}</td>
                    <td>{p.responsible_team}</td>
                    <td className="tabular" style={{ fontSize: "0.82rem" }}>
                      {p.due_at ? new Date(p.due_at).toLocaleDateString() : "No due date"}
                    </td>
                    <td>
                      <span className={`badge ${PROMISE_BADGE[p.status] || "badge-neutral"}`}>
                        {p.status === "OVERDUE" ? <AlertCircle size={12} /> : p.status === "COMPLETED" ? <CheckCircle2 size={12} /> : <Clock size={12} />}
                        {p.status}
                      </span>
                    </td>
                    <td>
                      <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                        {p.status !== "COMPLETED" && p.status !== "CANCELLED" && (
                          <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleStatusUpdate(p.id, "COMPLETED")}>
                            Mark Completed
                          </button>
                        )}
                        {p.status === "PENDING" && (
                          <button type="button" className="btn btn-ghost btn-sm" onClick={() => handleStatusUpdate(p.id, "IN_PROGRESS")}>
                            In Progress
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <Modal open={createOpen} title="Record Explicit Commitment" onClose={() => setCreateOpen(false)}>
        <form onSubmit={handleCreate} style={{ display: "grid", gap: 12 }}>
          {isAdmin && (
            <label style={{ display: "grid", gap: 5, fontSize: "0.84rem", fontWeight: 600 }}>
              Customer
              <select className="select" value={form.customer_id} onChange={(e) => setForm((p) => ({ ...p, customer_id: e.target.value }))}>
                {customers.map((c) => (
                  <option key={c.customer_id} value={c.customer_id}>{c.full_name}</option>
                ))}
              </select>
            </label>
          )}
          <label style={{ display: "grid", gap: 5, fontSize: "0.84rem", fontWeight: 600 }}>
            Commitment Description
            <input
              className="input"
              required
              minLength={4}
              placeholder="e.g., Follow up with crash log engineering findings"
              value={form.promise_text}
              onChange={(e) => setForm((p) => ({ ...p, promise_text: e.target.value }))}
            />
          </label>
          <div className="two-col" style={{ gap: 10 }}>
            <label style={{ display: "grid", gap: 5, fontSize: "0.84rem", fontWeight: 600 }}>
              Responsible Team
              <input className="input" value={form.responsible_team} onChange={(e) => setForm((p) => ({ ...p, responsible_team: e.target.value }))} />
            </label>
            <label style={{ display: "grid", gap: 5, fontSize: "0.84rem", fontWeight: 600 }}>
              Due Date
              <input className="input" type="date" value={form.due_at} onChange={(e) => setForm((p) => ({ ...p, due_at: e.target.value }))} />
            </label>
          </div>
          <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: "0.82rem" }}>
            <input type="checkbox" checked={form.confirmed} onChange={(e) => setForm((p) => ({ ...p, confirmed: e.target.checked }))} />
            Confirm this is an explicit commitment (never auto-created from uncertain guesses)
          </label>
          <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setCreateOpen(false)}>Cancel</button>
            <button type="submit" className="btn btn-primary btn-sm" disabled={saving}>
              {saving ? "Saving..." : "Save Promise"}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
