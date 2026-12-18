import React, { useCallback, useEffect, useState } from "react";
import { History, MessageSquare, Search } from "lucide-react";
import { api } from "../api/client";
import { useAuth } from "../context/AuthContext";
import { EmptyState, LoadingSkeleton, Modal, OutcomeBadge } from "./ui/Primitives";
import { MarkdownMessage } from "./ui/MarkdownMessage";

const CATEGORIES = [
  "all",
  "authentication",
  "payment",
  "order",
  "delivery",
  "account",
  "technical_error",
  "product",
  "general_inquiry",
];

export function ConversationHistory({ initialSearch = "", onOpenInWorkspace }) {
  const { isAdmin } = useAuth();
  const [items, setItems] = useState([]);
  const [total, setTotal] = useState(0);
  const [customers, setCustomers] = useState([]);

  const [search, setSearch] = useState(initialSearch);
  const [category, setCategory] = useState("all");
  const [statusFilter, setStatusFilter] = useState("all");
  const [customerFilter, setCustomerFilter] = useState("");
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");

  const [selectedDetail, setSelectedDetail] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    if (initialSearch) setSearch(initialSearch);
  }, [initialSearch]);

  useEffect(() => {
    if (!isAdmin) return;
    api.listCustomers({ status: "all", limit: 50 }).then((r) => setCustomers(r.items || [])).catch(() => {});
  }, [isAdmin]);

  const loadList = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const res = await api.listConversations({
        q: search,
        issueCategory: category,
        status: statusFilter,
        customerId: customerFilter,
        startDate: startDate ? `${startDate}T00:00:00` : "",
        endDate: endDate ? `${endDate}T23:59:59` : "",
        limit: 40,
      });
      setItems(res.items || []);
      setTotal(res.total || 0);
    } catch (err) {
      setError(err.message || "Failed to load conversations");
    } finally {
      setLoading(false);
    }
  }, [search, category, statusFilter, customerFilter, startDate, endDate]);

  useEffect(() => {
    loadList();
  }, [loadList]);

  async function openDetail(convId) {
    try {
      const detail = await api.getConversation(convId);
      setSelectedDetail(detail);
    } catch (err) {
      setError(err.message || "Could not load conversation details");
    }
  }

  return (
    <div style={{ maxWidth: 1280, width: "100%", margin: "0 auto", display: "flex", flexDirection: "column", gap: 14 }}>
      <div className="card memory-control-bar">
        <div className="memory-bar-left" style={{ gap: 8 }}>
          <div className="search-input-wrap" style={{ minWidth: 0, flex: "1 1 200px" }}>
            <Search size={14} className="search-input-icon" />
            <input
              className="input search-input-field memory-control"
              placeholder="Search conversations or message text..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          {isAdmin && (
            <select className="select memory-control" style={{ width: "min(175px, 100%)" }} value={customerFilter} onChange={(e) => setCustomerFilter(e.target.value)}>
              <option value="">All Customers</option>
              {customers.map((c) => (
                <option key={c.customer_id} value={c.customer_id}>{c.full_name}</option>
              ))}
            </select>
          )}
          <select className="select memory-control" style={{ width: "min(165px, 100%)" }} value={category} onChange={(e) => setCategory(e.target.value)}>
            {CATEGORIES.map((c) => (
              <option key={c} value={c}>{c === "all" ? "All Categories" : c.replace(/_/g, " ")}</option>
            ))}
          </select>
          <select className="select memory-control" style={{ width: 155 }} value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
            <option value="all">All Statuses</option>
            <option value="unresolved">Unresolved</option>
            <option value="needs_feedback">Awaiting Feedback</option>
            <option value="resolved">Resolved</option>
            <option value="escalated">Escalated</option>
          </select>
          <input className="input memory-control" style={{ width: 142 }} type="date" aria-label="Start date" value={startDate} onChange={(e) => setStartDate(e.target.value)} />
          <input className="input memory-control" style={{ width: 142 }} type="date" aria-label="End date" value={endDate} onChange={(e) => setEndDate(e.target.value)} />
        </div>
        <span className="badge badge-neutral tabular" style={{ height: 28 }}>{total} total</span>
      </div>

      {error && <div className="card" style={{ padding: 14, color: "var(--error)" }}>{error}</div>}

      <div className="card" style={{ overflow: "hidden" }}>
        {loading ? (
          <div style={{ padding: 16 }}><LoadingSkeleton rows={4} height={52} /></div>
        ) : items.length === 0 ? (
          <EmptyState icon={History} title="No conversations match these filters" description="Adjust your search, category, status, or date range." />
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Customer</th>
                  <th>Issue</th>
                  <th>Last Message</th>
                  <th>Date</th>
                  <th>Status</th>
                  <th>Resolution Outcome</th>
                </tr>
              </thead>
              <tbody>
                {items.map((c) => (
                  <tr key={c.id} style={{ cursor: "pointer" }} onClick={() => openDetail(c.id)}>
                    <td>
                      <strong>{c.customer_name || "Customer"}</strong>
                      <div style={{ fontSize: "0.75rem", color: "var(--text-secondary)" }}>{c.issue_category.replace(/_/g, " ")}</div>
                    </td>
                    <td style={{ maxWidth: 220, fontWeight: 500 }}>{c.title}</td>
                    <td style={{ maxWidth: 280, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", color: "var(--text-secondary)" }}>
                      {c.last_message || "-"}
                    </td>
                    <td className="tabular" style={{ fontSize: "0.8rem", color: "var(--text-secondary)" }}>
                      {new Date(c.updated_at).toLocaleString()}
                    </td>
                    <td><OutcomeBadge status={c.status} /></td>
                    <td><OutcomeBadge status={c.resolution_status || "open"} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <Modal open={Boolean(selectedDetail)} title={selectedDetail?.conversation?.title || "Conversation Detail"} onClose={() => setSelectedDetail(null)}>
        {selectedDetail && (
          <div style={{ display: "grid", gap: 14 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
              <OutcomeBadge status={selectedDetail.conversation.status} />
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => {
                  const id = selectedDetail.conversation.id;
                  setSelectedDetail(null);
                  onOpenInWorkspace(id);
                }}
              >
                <MessageSquare size={14} /> Open in Support Workspace
              </button>
            </div>
            <div style={{ display: "grid", gap: 8, maxHeight: 320, overflowY: "auto" }}>
              {selectedDetail.messages.map((m) => (
                <div key={m.id} style={{ padding: 10, borderRadius: 8, background: m.sender_type === "customer" ? "var(--accent-light)" : "var(--bg)", border: "1px solid var(--border)", fontSize: "0.85rem" }}>
                  <div style={{ fontSize: "0.72rem", fontWeight: 700, color: "var(--text-secondary)" }}>
                    {m.sender_type === "customer" ? "Customer" : "RecallDesk AI"} • {new Date(m.created_at).toLocaleString()}
                  </div>
                  <div style={{ marginTop: 4 }}>
                    {m.sender_type === "ai" ? <MarkdownMessage content={m.content} /> : m.content}
                  </div>
                </div>
              ))}
            </div>
            {selectedDetail.recommendations?.length > 0 && (
              <div style={{ borderTop: "1px solid var(--border)", paddingTop: 10 }}>
                <div style={{ fontSize: "0.75rem", fontWeight: 700, color: "var(--text-muted)", marginBottom: 6 }}>RECOMMENDATIONS & OUTCOMES</div>
                <div style={{ display: "grid", gap: 6 }}>
                  {selectedDetail.recommendations.map((r) => (
                    <div key={r.id} style={{ display: "flex", alignItems: "center", gap: 8, fontSize: "0.83rem" }}>
                      <OutcomeBadge status={r.status} />
                      <span>{r.recommended_action}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </Modal>
    </div>
  );
}
