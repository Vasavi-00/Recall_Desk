import React, { useCallback, useEffect, useState } from "react";
import { BookOpen, Plus, Search } from "lucide-react";
import { api } from "../api/client";
import { useAuth } from "../context/AuthContext";
import { useToast } from "../context/ToastContext";
import { EmptyState, LoadingSkeleton, Modal } from "./ui/Primitives";

export function KnowledgeBasePage() {
  const { isAdmin } = useAuth();
  const { addToast } = useToast();

  const [items, setItems] = useState([]);
  const [q, setQ] = useState("");
  const [category, setCategory] = useState("all");
  const [loading, setLoading] = useState(true);
  const [createOpen, setCreateOpen] = useState(false);
  const [form, setForm] = useState({ title: "", category: "authentication", product_version: "All", summary: "", stepsText: "" });

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.listKnowledge({ q, category });
      setItems(res.items || []);
    } catch (err) {
      addToast(err.message || "Failed to load Knowledge Base", "error");
    } finally {
      setLoading(false);
    }
  }, [q, category, addToast]);

  useEffect(() => {
    load();
  }, [load]);

  async function handleCreate(e) {
    e.preventDefault();
    try {
      await api.createKnowledge({
        title: form.title,
        category: form.category,
        product_version: form.product_version,
        summary: form.summary,
        steps: form.stepsText.split("\n").map((s) => s.trim()).filter(Boolean),
        symptom_keywords: form.title.toLowerCase().split(/\s+/).filter((w) => w.length > 3),
      });
      addToast("Knowledge article published", "success");
      setCreateOpen(false);
      setForm({ title: "", category: "authentication", product_version: "All", summary: "", stepsText: "" });
      load();
    } catch (err) {
      addToast(err.message || "Failed to publish article", "error");
    }
  }

  return (
    <div style={{ maxWidth: 1280, width: "100%", margin: "0 auto", display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="card memory-control-bar">
        <div className="memory-bar-left">
          <div className="search-input-wrap" style={{ minWidth: 0, flex: "1 1 200px", maxWidth: 360 }}>
            <Search size={14} className="search-input-icon" />
            <input className="input search-input-field memory-control" placeholder="Search support playbooks..." value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
          <select className="select memory-control" style={{ width: "min(190px, 100%)" }} value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value="all">All Categories</option>
            <option value="authentication">Authentication</option>
            <option value="application_crash">Application Crash</option>
            <option value="payment">Payment</option>
            <option value="technical_error">Technical Error</option>
            <option value="general_inquiry">General Inquiry</option>
          </select>
        </div>
        {isAdmin && (
          <button type="button" className="btn btn-primary btn-sm" onClick={() => setCreateOpen(true)}>
            <Plus size={14} /> Add Playbook
          </button>
        )}
      </div>

      {loading ? (
        <LoadingSkeleton rows={3} height={90} />
      ) : items.length === 0 ? (
        <EmptyState icon={BookOpen} title="No matching articles" description="Try broadening your search terms or category filter." />
      ) : (
        <div className="two-col">
          {items.map((kb) => (
            <div key={kb.id} className="card" style={{ padding: 18, display: "grid", gap: 10 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                <span className="badge badge-accent" style={{ textTransform: "capitalize" }}>{kb.category?.replace(/_/g, " ")}</span>
                <span className="badge badge-neutral">Version: {kb.product_version || "All"}</span>
              </div>
              <h3 style={{ fontSize: "1rem" }}>{kb.title}</h3>
              <p style={{ fontSize: "0.84rem", color: "var(--text-secondary)" }}>{kb.summary}</p>
              {kb.steps?.length > 0 && (
                <ol style={{ margin: 0, paddingLeft: 18, fontSize: "0.83rem", display: "grid", gap: 4 }}>
                  {kb.steps.map((st, idx) => <li key={idx}>{st}</li>)}
                </ol>
              )}
            </div>
          ))}
        </div>
      )}

      <Modal open={createOpen} title="Publish Knowledge Base Playbook" onClose={() => setCreateOpen(false)}>
        <form onSubmit={handleCreate} style={{ display: "grid", gap: 12 }}>
          <input className="input" required placeholder="Article title" value={form.title} onChange={(e) => setForm((p) => ({ ...p, title: e.target.value }))} />
          <div className="two-col" style={{ gap: 10 }}>
            <select className="select" value={form.category} onChange={(e) => setForm((p) => ({ ...p, category: e.target.value }))}>
              <option value="authentication">Authentication</option>
              <option value="application_crash">Application Crash</option>
              <option value="payment">Payment</option>
              <option value="technical_error">Technical Error</option>
            </select>
            <input className="input" placeholder="Product version (e.g., 2.4.x)" value={form.product_version} onChange={(e) => setForm((p) => ({ ...p, product_version: e.target.value }))} />
          </div>
          <textarea className="textarea" rows={2} required placeholder="Concise summary" value={form.summary} onChange={(e) => setForm((p) => ({ ...p, summary: e.target.value }))} />
          <textarea className="textarea" rows={4} required placeholder="Troubleshooting steps (one per line)" value={form.stepsText} onChange={(e) => setForm((p) => ({ ...p, stepsText: e.target.value }))} />
          <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setCreateOpen(false)}>Cancel</button>
            <button type="submit" className="btn btn-primary btn-sm">Publish Playbook</button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
