import React, { useCallback, useEffect, useState } from "react";
import { Archive, Brain, Edit3, MessageSquare, RotateCcw, Search, UserPlus, Users } from "lucide-react";
import { api } from "../api/client";
import { useToast } from "../context/ToastContext";
import { ConfirmDialog, EmptyState, LoadingSkeleton, Modal, OutcomeBadge } from "./ui/Primitives";

export function CustomerManagement({ onOpenChatForCustomer, onExploreMemoryForCustomer }) {
  const { addToast } = useToast();
  const [items, setItems] = useState([]);
  const [total, setTotal] = useState(0);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("active");
  const [selectedDetail, setSelectedDetail] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadingDetail, setLoadingDetail] = useState(false);

  const [createOpen, setCreateOpen] = useState(false);
  const [editOpen, setEditOpen] = useState(false);
  const [archiveTarget, setArchiveTarget] = useState(null);
  const [submitting, setSubmitting] = useState(false);

  const [form, setForm] = useState({ full_name: "", email: "", password: "RecallDemoUser1!", tier: "standard", constraintsText: "" });
  const [editForm, setEditForm] = useState({ full_name: "", tier: "standard", constraintsText: "" });

  const loadCustomers = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.listCustomers({ q: search, status: statusFilter, limit: 50 });
      setItems(res.items || []);
      setTotal(res.total || 0);
    } catch (err) {
      addToast(err.message || "Failed to load customers", "error");
    } finally {
      setLoading(false);
    }
  }, [search, statusFilter, addToast]);

  useEffect(() => {
    loadCustomers();
  }, [loadCustomers]);

  async function selectCustomer(customerId) {
    setLoadingDetail(true);
    try {
      const detail = await api.getCustomer(customerId);
      setSelectedDetail(detail);
    } catch (err) {
      addToast(err.message || "Could not load customer details", "error");
    } finally {
      setLoadingDetail(false);
    }
  }

  async function handleCreate(e) {
    e.preventDefault();
    setSubmitting(true);
    try {
      const constraints = form.constraintsText.split("\n").map((s) => s.trim()).filter(Boolean);
      const created = await api.createCustomer({
        full_name: form.full_name,
        email: form.email,
        password: form.password,
        tier: form.tier,
        constraints,
      });
      addToast(`Created customer ${created.full_name} (${created.bank_id})`, "success");
      setCreateOpen(false);
      setForm({ full_name: "", email: "", password: "RecallDemoUser1!", tier: "standard", constraintsText: "" });
      loadCustomers();
      setSelectedDetail(created);
    } catch (err) {
      addToast(err.message || "Failed to create customer", "error");
    } finally {
      setSubmitting(false);
    }
  }

  function openEditModal() {
    if (!selectedDetail) return;
    setEditForm({
      full_name: selectedDetail.full_name,
      tier: selectedDetail.tier,
      constraintsText: (selectedDetail.constraints || []).join("\n"),
    });
    setEditOpen(true);
  }

  async function handleEdit(e) {
    e.preventDefault();
    if (!selectedDetail) return;
    setSubmitting(true);
    try {
      const constraints = editForm.constraintsText.split("\n").map((s) => s.trim()).filter(Boolean);
      const updated = await api.updateCustomer(selectedDetail.customer_id, {
        full_name: editForm.full_name,
        tier: editForm.tier,
        constraints,
      });
      setSelectedDetail(updated);
      setEditOpen(false);
      addToast("Customer updated", "success");
      loadCustomers();
    } catch (err) {
      addToast(err.message || "Failed to update customer", "error");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleArchiveConfirm() {
    if (!archiveTarget) return;
    setSubmitting(true);
    try {
      const nextArchived = !archiveTarget.is_archived;
      const updated = await api.archiveCustomer(archiveTarget.customer_id, nextArchived);
      addToast(nextArchived ? "Customer archived" : "Customer restored", "success");
      setArchiveTarget(null);
      if (selectedDetail?.customer_id === updated.customer_id) setSelectedDetail(updated);
      loadCustomers();
    } catch (err) {
      addToast(err.message || "Archive operation failed", "error");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div style={{ maxWidth: 1280, width: "100%", margin: "0 auto", display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="card memory-control-bar">
        <div className="memory-bar-left">
          <div className="search-input-wrap" style={{ minWidth: 0, flex: "1 1 200px", maxWidth: 340 }}>
            <Search size={14} className="search-input-icon" />
            <input className="input search-input-field memory-control" placeholder="Search by name, email, or bank ID..." value={search} onChange={(e) => setSearch(e.target.value)} />
          </div>
          <select className="select memory-control" style={{ width: "min(165px, 100%)" }} value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
            <option value="active">Active Customers</option>
            <option value="archived">Archived</option>
            <option value="all">All Statuses</option>
          </select>
          <span className="badge badge-neutral tabular">{total} customers</span>
        </div>

        <button type="button" className="btn btn-primary btn-sm" style={{ height: 36 }} onClick={() => setCreateOpen(true)}>
          <UserPlus size={15} /> Create Customer
        </button>
      </div>

      <div className="grid-asymmetric">
        <div className="card" style={{ overflow: "hidden" }}>
          {loading ? (
            <div style={{ padding: 16 }}><LoadingSkeleton rows={4} height={54} /></div>
          ) : items.length === 0 ? (
            <EmptyState icon={Users} title="No customers found" description="Try another search filter or add a new customer." />
          ) : (
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Customer</th>
                    <th>Tier</th>
                    <th>Issues</th>
                    <th>Last Interaction</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((c) => (
                    <tr
                      key={c.customer_id}
                      onClick={() => selectCustomer(c.customer_id)}
                      style={{
                        cursor: "pointer",
                        background: selectedDetail?.customer_id === c.customer_id ? "var(--accent-light)" : undefined,
                      }}
                    >
                      <td>
                        <div style={{ fontWeight: 600 }}>{c.full_name}</div>
                        <div style={{ fontSize: "0.76rem", color: "var(--text-secondary)" }}>{c.email}</div>
                      </td>
                      <td><span className="badge badge-neutral">{c.tier}</span></td>
                      <td className="tabular">{c.issue_count} ({c.unresolved_count} open)</td>
                      <td className="tabular" style={{ fontSize: "0.79rem", color: "var(--text-secondary)" }}>
                        {c.last_interaction_at ? new Date(c.last_interaction_at).toLocaleDateString() : "Never"}
                      </td>
                      <td>
                        <span className={`badge ${c.is_archived ? "badge-warning" : "badge-success"}`}>
                          {c.is_archived ? "Archived" : "Active"}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="card" style={{ padding: 20 }}>
          {loadingDetail ? (
            <LoadingSkeleton rows={4} height={60} />
          ) : !selectedDetail ? (
            <EmptyState icon={Users} title="Select a customer" description="Inspect profile details, issue history, memory bank, or edit/archive records." />
          ) : (
            <div style={{ display: "grid", gap: 16 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 10, flexWrap: "wrap" }}>
                <div>
                  <h3 style={{ fontSize: "1.12rem" }}>{selectedDetail.full_name}</h3>
                  <div style={{ fontSize: "0.82rem", color: "var(--text-secondary)", marginTop: 2 }}>
                    {selectedDetail.email} • <code>{selectedDetail.bank_id}</code>
                  </div>
                </div>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  <button type="button" className="btn btn-secondary btn-sm" onClick={openEditModal}>
                    <Edit3 size={13} /> Edit
                  </button>
                  <button type="button" className="btn btn-danger btn-sm" onClick={() => setArchiveTarget(selectedDetail)}>
                    {selectedDetail.is_archived ? <RotateCcw size={13} /> : <Archive size={13} />}
                    {selectedDetail.is_archived ? "Restore" : "Archive"}
                  </button>
                </div>
              </div>

              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                <button type="button" className="btn btn-primary btn-sm" onClick={() => onOpenChatForCustomer(selectedDetail.customer_id)}>
                  <MessageSquare size={13} /> Open Support Chat
                </button>
                <button type="button" className="btn btn-secondary btn-sm" onClick={() => onExploreMemoryForCustomer(selectedDetail.customer_id)}>
                  <Brain size={13} /> Explore Memory
                </button>
              </div>

              <div style={{ padding: 12, borderRadius: 9, background: "var(--bg)", border: "1px solid var(--border)", fontSize: "0.83rem" }}>
                <div><strong>Tier:</strong> {selectedDetail.tier}</div>
                <div style={{ marginTop: 4 }}>
                  <strong>Constraints:</strong>{" "}
                  {selectedDetail.constraints?.length ? selectedDetail.constraints.join(", ") : "None recorded"}
                </div>
              </div>

              <div>
                <div style={{ fontSize: "0.78rem", fontWeight: 700, color: "var(--text-secondary)", marginBottom: 8 }}>
                  ISSUE HISTORY ({selectedDetail.issues?.length || 0})
                </div>
                {selectedDetail.issues?.length ? (
                  <div style={{ display: "grid", gap: 7, maxHeight: 210, overflowY: "auto" }}>
                    {selectedDetail.issues.map((iss) => (
                      <div key={iss.id} style={{ padding: 9, borderRadius: 8, border: "1px solid var(--border)", display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                        <span style={{ fontSize: "0.83rem" }}>{iss.title}</span>
                        <OutcomeBadge status={iss.status} />
                      </div>
                    ))}
                  </div>
                ) : (
                  <p style={{ fontSize: "0.83rem", color: "var(--text-muted)" }}>No issues logged.</p>
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      <Modal open={createOpen} title="Create Customer Profile" onClose={() => setCreateOpen(false)}>
        <form onSubmit={handleCreate} style={{ display: "grid", gap: 12 }}>
          <label style={{ display: "grid", gap: 4, fontSize: "0.83rem", fontWeight: 600 }}>
            Full Name
            <input className="input" required minLength={2} value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} placeholder="Maya Lin" />
          </label>
          <label style={{ display: "grid", gap: 4, fontSize: "0.83rem", fontWeight: 600 }}>
            Email
            <input className="input" type="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} placeholder="maya@company.com" />
          </label>
          <label style={{ display: "grid", gap: 4, fontSize: "0.83rem", fontWeight: 600 }}>
            Initial Password (min 8 chars)
            <input className="input" type="password" required minLength={8} value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
          </label>
          <label style={{ display: "grid", gap: 4, fontSize: "0.83rem", fontWeight: 600 }}>
            Support Tier
            <select className="select" value={form.tier} onChange={(e) => setForm({ ...form, tier: e.target.value })}>
              <option value="standard">Standard</option>
              <option value="pro">Pro</option>
              <option value="enterprise">Enterprise</option>
            </select>
          </label>
          <label style={{ display: "grid", gap: 4, fontSize: "0.83rem", fontWeight: 600 }}>
            Constraints (one per line)
            <textarea className="textarea" rows={3} value={form.constraintsText} onChange={(e) => setForm({ ...form, constraintsText: e.target.value })} placeholder="No SMS verification" />
          </label>
          <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 6 }}>
            <button type="button" className="btn btn-secondary" onClick={() => setCreateOpen(false)}>Cancel</button>
            <button type="submit" className="btn btn-primary" disabled={submitting}>{submitting ? "Creating..." : "Create Customer"}</button>
          </div>
        </form>
      </Modal>

      <Modal open={editOpen} title="Edit Customer Profile" onClose={() => setEditOpen(false)}>
        <form onSubmit={handleEdit} style={{ display: "grid", gap: 12 }}>
          <label style={{ display: "grid", gap: 4, fontSize: "0.83rem", fontWeight: 600 }}>
            Full Name
            <input className="input" required minLength={2} value={editForm.full_name} onChange={(e) => setEditForm({ ...editForm, full_name: e.target.value })} />
          </label>
          <label style={{ display: "grid", gap: 4, fontSize: "0.83rem", fontWeight: 600 }}>
            Support Tier
            <select className="select" value={editForm.tier} onChange={(e) => setEditForm({ ...editForm, tier: e.target.value })}>
              <option value="standard">Standard</option>
              <option value="pro">Pro</option>
              <option value="enterprise">Enterprise</option>
            </select>
          </label>
          <label style={{ display: "grid", gap: 4, fontSize: "0.83rem", fontWeight: 600 }}>
            Constraints (one per line)
            <textarea className="textarea" rows={3} value={editForm.constraintsText} onChange={(e) => setEditForm({ ...editForm, constraintsText: e.target.value })} />
          </label>
          <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 6 }}>
            <button type="button" className="btn btn-secondary" onClick={() => setEditOpen(false)}>Cancel</button>
            <button type="submit" className="btn btn-primary" disabled={submitting}>{submitting ? "Saving..." : "Save Changes"}</button>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        open={Boolean(archiveTarget)}
        title={archiveTarget?.is_archived ? "Restore Customer" : "Archive Customer"}
        message={
          archiveTarget?.is_archived
            ? `Restore ${archiveTarget?.full_name} to active support status?`
            : `Archive ${archiveTarget?.full_name}? Their Hindsight memory bank and historical records remain preserved.`
        }
        confirmLabel={archiveTarget?.is_archived ? "Restore" : "Archive"}
        danger={!archiveTarget?.is_archived}
        loading={submitting}
        onCancel={() => setArchiveTarget(null)}
        onConfirm={handleArchiveConfirm}
      />
    </div>
  );
}
