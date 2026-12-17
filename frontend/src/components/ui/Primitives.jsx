import React from "react";
import { AlertTriangle, CheckCircle2, Clock, HelpCircle, Sparkles, X, XCircle } from "lucide-react";

export function OutcomeBadge({ status, labelOverride = null }) {
  const normalized = String(status || "unknown").toLowerCase();
  const map = {
    successful: { cls: "badge-success", label: "Successful", icon: CheckCircle2 },
    resolved: { cls: "badge-success", label: "Resolved", icon: CheckCircle2 },
    failed: { cls: "badge-error", label: "Failed", icon: XCircle },
    unresolved: { cls: "badge-warning", label: "Unresolved", icon: AlertTriangle },
    attempted: { cls: "badge-accent", label: "Attempted", icon: Clock },
    in_progress: { cls: "badge-accent", label: "In Progress", icon: Clock },
    ai_suggested: { cls: "badge-neutral", label: "AI Suggested (Unconfirmed)", icon: Sparkles },
    not_tried: { cls: "badge-neutral", label: "Not Tried Yet", icon: HelpCircle },
    needs_more_help: { cls: "badge-warning", label: "Needs More Help", icon: AlertTriangle },
    escalated: { cls: "badge-warning", label: "Escalated", icon: AlertTriangle },
    needs_feedback: { cls: "badge-accent", label: "Awaiting Feedback", icon: Clock },
    open: { cls: "badge-accent", label: "Open", icon: Clock },
  };
  const cfg = map[normalized] || { cls: "badge-neutral", label: normalized.replace(/_/g, " "), icon: HelpCircle };
  const Icon = cfg.icon;
  return (
    <span className={`badge ${cfg.cls}`}>
      <Icon size={12} />
      {labelOverride || cfg.label}
    </span>
  );
}

export function StatCard({ label, value, hint, icon: Icon, tone = "default" }) {
  const toneColor =
    tone === "success"
      ? "var(--success)"
      : tone === "error"
      ? "var(--error)"
      : tone === "warning"
      ? "var(--warning)"
      : tone === "accent"
      ? "var(--accent)"
      : "var(--text)";
  return (
    <div className="card" style={{ padding: "18px 20px", display: "flex", flexDirection: "column", gap: 8 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
        <span style={{ fontSize: "0.81rem", fontWeight: 600, color: "var(--text-secondary)" }}>{label}</span>
        {Icon && (
          <span
            style={{
              width: 28,
              height: 28,
              borderRadius: 8,
              background: "var(--bg)",
              border: "1px solid var(--border)",
              display: "grid",
              placeItems: "center",
              color: toneColor,
            }}
          >
            <Icon size={14} />
          </span>
        )}
      </div>
      <div className="tabular" style={{ fontSize: "1.65rem", fontWeight: 800, color: toneColor, fontFamily: '"Plus Jakarta Sans", sans-serif' }}>
        {value}
      </div>
      {hint && <div style={{ fontSize: "0.78rem", color: "var(--text-secondary)" }}>{hint}</div>}
    </div>
  );
}

export function ChartCard({ title, subtitle, action, children }) {
  return (
    <div className="card" style={{ padding: 20, display: "flex", flexDirection: "column", gap: 14 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12, flexWrap: "wrap" }}>
        <div>
          <h3 style={{ fontSize: "1rem" }}>{title}</h3>
          {subtitle && <p style={{ fontSize: "0.81rem", color: "var(--text-secondary)", marginTop: 3 }}>{subtitle}</p>}
        </div>
        {action}
      </div>
      {children}
    </div>
  );
}

export function EmptyState({ icon: Icon, title, description, action }) {
  return (
    <div className="empty-state">
      {Icon && (
        <div
          style={{
            width: 44,
            height: 44,
            borderRadius: 12,
            background: "var(--accent-light)",
            color: "var(--accent)",
            display: "grid",
            placeItems: "center",
            margin: "0 auto 12px",
          }}
        >
          <Icon size={20} />
        </div>
      )}
      <h4 style={{ fontSize: "0.98rem", marginBottom: 6 }}>{title}</h4>
      {description && <p style={{ fontSize: "0.85rem", maxWidth: 420, margin: "0 auto", color: "var(--text-secondary)" }}>{description}</p>}
      {action && <div style={{ marginTop: 14 }}>{action}</div>}
    </div>
  );
}

export function LoadingSkeleton({ rows = 3, height = 64 }) {
  return (
    <div style={{ display: "grid", gap: 12 }}>
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="skeleton" style={{ height }} />
      ))}
    </div>
  );
}

export function Modal({ open, title, onClose, children }) {
  if (!open) return null;
  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label={title}>
      <div className="modal-card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 16 }}>
          <h3 style={{ fontSize: "1.08rem" }}>{title}</h3>
          <button type="button" className="btn btn-ghost btn-sm" onClick={onClose} aria-label="Close modal">
            <X size={16} />
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}

export function ConfirmDialog({ open, title, message, confirmLabel = "Confirm", danger = false, onCancel, onConfirm, loading = false }) {
  return (
    <Modal open={open} title={title} onClose={onCancel}>
      <p style={{ fontSize: "0.9rem", color: "var(--text-secondary)", lineHeight: 1.55 }}>{message}</p>
      <div style={{ display: "flex", justifyContent: "flex-end", gap: 10, marginTop: 20 }}>
        <button type="button" className="btn btn-secondary" onClick={onCancel} disabled={loading}>
          Cancel
        </button>
        <button
          type="button"
          className={`btn ${danger ? "btn-danger" : "btn-primary"}`}
          onClick={onConfirm}
          disabled={loading}
        >
          {loading ? "Processing..." : confirmLabel}
        </button>
      </div>
    </Modal>
  );
}
