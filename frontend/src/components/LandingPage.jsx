import React, { useState } from "react";
import {
  ArrowRight,
  Brain,
  CheckCircle2,
  Database,
  History,
  Lock,
  ShieldAlert,
  TrendingUp,
} from "lucide-react";

const STAGES = [
  {
    id: "s1",
    tab: "1. First Inquiry",
    badge: "AI Suggested (Unconfirmed)",
    badgeClass: "badge-accent",
    customer: "I cannot log into my account after changing my email.",
    agent: "Let's try resetting your account password first and see if that restores access.",
    memoryNote: "Stored in Sarah Lee's Hindsight bank as an unconfirmed recommendation.",
  },
  {
    id: "s2",
    tab: "2. Confirmed Failure",
    badge: "Previously Attempted (Failed)",
    badgeClass: "badge-error",
    customer: "I reset my password, but I still cannot log in.",
    agent: "Recorded as a verified customer failure. Password reset will be blocked in future turns.",
    memoryNote: "Verified outcome persisted to Hindsight + relational outcomes table.",
  },
  {
    id: "s3",
    tab: "3. Next Session",
    badge: "Outcome-Aware Prevention",
    badgeClass: "badge-success",
    customer: "Back again: what should I try next to fix my login problem?",
    agent:
      "Since you already confirmed resetting your password did not resolve this, let's skip that step and check for an SSO or 2FA error on the login screen.",
    memoryNote: "Cross-session continuity prevented repeating the failed password reset.",
  },
];

export function LandingPage({ onGetStarted, onSignIn, onOpenPrivacy, onOpenTerms }) {
  const [idx, setIdx] = useState(0);
  const current = STAGES[idx];

  return (
    <div style={{ background: "var(--bg)", minHeight: "100vh" }}>
      <header className="landing-nav">
        <div className="landing-nav-inner">
          <div className="brand-mark">
            <div className="brand-icon">
              <Brain size={17} />
            </div>
            <span>RecallDesk</span>
          </div>
          <div style={{ display: "flex", gap: 10 }}>
            <button type="button" className="btn btn-secondary" onClick={onSignIn}>
              Sign In
            </button>
            <button type="button" className="btn btn-primary" onClick={onGetStarted}>
              Open Workspace <ArrowRight size={15} />
            </button>
          </div>
        </div>
      </header>

      <section className="hero-section">
        <div>
          <span className="badge badge-neutral">
            Per-Customer Support Memory &amp; Outcome Ledger
          </span>
          <h1 className="hero-title">
            Customer support workspace with verified troubleshooting history.
          </h1>
          <p className="hero-subtitle">
            RecallDesk retrieves your prior support tickets, blocks solutions you already marked
            as failed, matches relevant Knowledge Base playbooks, and records every verified
            resolution in one place.
          </p>
          <div style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
            <button type="button" className="btn btn-primary btn-lg" onClick={onGetStarted}>
              Create Workspace <ArrowRight size={16} />
            </button>
            <button type="button" className="btn btn-secondary btn-lg" onClick={onSignIn}>
              Explore Demo Accounts
            </button>
          </div>
        </div>

        <div className="card-elevated" style={{ padding: 22 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 14, gap: 8 }}>
            <strong style={{ fontSize: "0.94rem" }}>Memory Continuity Walkthrough</strong>
            <span className={`badge ${current.badgeClass}`}>{current.badge}</span>
          </div>
          <div className="walkthrough-tabs">
            {STAGES.map((s, i) => (
              <button
                key={s.id}
                type="button"
                className={`btn btn-sm ${i === idx ? "btn-primary" : "btn-secondary"}`}
                onClick={() => setIdx(i)}
              >
                {s.tab}
              </button>
            ))}
          </div>
          <div style={{ display: "grid", gap: 10 }}>
            <div style={{ padding: 12, borderRadius: 10, background: "var(--accent-light)", border: "1px solid var(--accent-border)" }}>
              <div style={{ fontSize: "0.72rem", fontWeight: 700, color: "var(--accent)" }}>CUSTOMER</div>
              <div style={{ marginTop: 4 }}>{current.customer}</div>
            </div>
            <div style={{ padding: 12, borderRadius: 10, background: "var(--bg)", border: "1px solid var(--border)" }}>
              <div style={{ fontSize: "0.72rem", fontWeight: 700, color: "var(--text-secondary)" }}>RECALLDESK SUPPORT</div>
              <div style={{ marginTop: 4 }}>{current.agent}</div>
            </div>
            <div style={{ padding: 10, borderRadius: 8, border: "1px dashed var(--border-strong)", fontSize: "0.82rem", color: "var(--text-secondary)" }}>
              <strong>Memory Ledger:</strong> {current.memoryNote}
            </div>
          </div>
        </div>
      </section>

      <section className="section-container">
        <h2 style={{ fontSize: "1.65rem" }}>Designed for support teams and customer continuity</h2>
        <div className="feature-grid">
          {[
            [ShieldAlert, "var(--error)", "Failed-Solution Prevention", "Flags previously unsuccessful steps and prevents repeating them in new sessions."],
            [CheckCircle2, "var(--success)", "Outcome-Aware Verification", "Tracks suggested, attempted, failed, and successful states separately from AI replies."],
            [History, "var(--accent)", "Customer Memory Timeline", "Chronological timeline built from real issues, recommendations, and verified feedback."],
            [Lock, "var(--accent)", "Isolated Memory Banks", "Per-customer Hindsight memory banks bound strictly to authenticated identity."],
            [Database, "var(--success)", "Customer & Case Workspace", "Three-panel support command center with customer profile and memory drawer."],
            [TrendingUp, "var(--warning)", "Database-Backed Analytics", "Measures resolution rates and prevented repeat failures strictly from recorded rows."],
          ].map(([Icon, color, title, desc]) => (
            <div key={title} className="card" style={{ padding: 20 }}>
              <Icon size={20} color={color} />
              <h3 style={{ marginTop: 12, fontSize: "1rem" }}>{title}</h3>
              <p style={{ marginTop: 6, color: "var(--text-secondary)", fontSize: "0.88rem" }}>{desc}</p>
            </div>
          ))}
        </div>
      </section>

      <footer style={{ borderTop: "1px solid var(--border)", padding: "20px 24px", background: "var(--surface)" }}>
        <div style={{ maxWidth: 1200, margin: "0 auto", display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12, fontSize: "0.8rem", color: "var(--text-secondary)" }}>
          <span>RecallDesk Customer Support Workspace</span>
          <div style={{ display: "flex", gap: 16 }}>
            <a href="/privacy" onClick={(e) => { if (onOpenPrivacy) { e.preventDefault(); onOpenPrivacy(); } }} style={{ color: "inherit", textDecoration: "none", fontWeight: 500 }}>Privacy Policy</a>
            <a href="/terms" onClick={(e) => { if (onOpenTerms) { e.preventDefault(); onOpenTerms(); } }} style={{ color: "inherit", textDecoration: "none", fontWeight: 500 }}>Terms &amp; Conditions</a>
          </div>
        </div>
      </footer>
    </div>
  );
}
