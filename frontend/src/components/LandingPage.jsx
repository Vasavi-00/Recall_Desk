import React, { useState } from "react";
import {
  ArrowRight,
  ArrowUp,
  BookOpen,
  Brain,
  CheckCircle2,
  Database,
  FileCode2,
  GitBranch,
  History,
  Lock,
  Menu,
  ShieldAlert,
  ShieldCheck,
  Terminal,
  X,
} from "lucide-react";

const STAGES = [
  {
    id: "s1",
    tab: "01 / First Inquiry",
    badge: "AI Suggested (Unconfirmed)",
    badgeClass: "badge-accent",
    customer: "My desktop app keeps crashing on startup on Windows 11 right after sync.",
    agent:
      "Direct next step: check Event Viewer under Windows Logs > Application for the faulting module, or launch once with `--safe-mode` to isolate third-party plugins.",
    ledger: {
      bank: "customer:account_104",
      category: "troubleshooting_suggestion",
      verification_status: "ai_suggestion",
      blocked_steps: "[]",
    },
  },
  {
    id: "s2",
    tab: "02 / Confirmed Failure",
    badge: "Outcome Recorded: Failed",
    badgeClass: "badge-error",
    customer: "I checked Event Viewer and already tried restarting and reinstalling. Still crashing.",
    agent:
      "Logged both inline attempts and Event Viewer collection as confirmed failed steps so no future session repeats them.",
    ledger: {
      bank: "customer:account_104",
      category: "confirmed_failure",
      verification_status: "confirmed_feedback",
      blocked_steps: '["restarting laptop", "reinstalling app"]',
    },
  },
  {
    id: "s3",
    tab: "03 / Next Session",
    badge: "Zero-Repeat Guard Active",
    badgeClass: "badge-success",
    customer: "It is still happening today. What should I try next?",
    agent:
      "Since restarting, reinstalling, and log collection did not resolve the Windows 11 crash, disable background sync on launch with `--disable-sync` and inspect `sync_state.json` from Playbook KB-204.",
    ledger: {
      bank: "customer:account_104",
      category: "recurrence_continuity",
      verification_status: "recurring_issue_anchored",
      blocked_steps: '["restart", "reinstall", "event_viewer"]',
    },
  },
];

const CAPABILITIES = [
  {
    icon: ShieldAlert,
    tone: "var(--error)",
    eyebrow: "EFFORT SHIELD",
    title: "Prose-Level Zero-Repeat Guard",
    desc: "Scans candidate troubleshooting drafts against confirmed failed attempts before delivery, blocking repeated instructions automatically.",
  },
  {
    icon: GitBranch,
    tone: "var(--accent)",
    eyebrow: "RESOLUTION DNA",
    title: "Vague Follow-Up Anchoring",
    desc: "Even context-free messages like 'it is still happening' anchor to the customer's active unresolved issue fingerprint across separate chats.",
  },
  {
    icon: BookOpen,
    tone: "var(--success)",
    eyebrow: "KNOWLEDGE BASE",
    title: "Playbook & FAQ Retrieval",
    desc: "Retrieves relevant admin playbooks from the relational Knowledge Base into the prompt while skipping steps already marked failed.",
  },
  {
    icon: History,
    tone: "var(--accent)",
    eyebrow: "EVIDENCE LEDGER",
    title: "Verified Outcome Separation",
    desc: "Separates unconfirmed AI suggestions from customer-verified failures, temporary fixes that relapsed, and permanent resolutions.",
  },
  {
    icon: Lock,
    tone: "var(--success)",
    eyebrow: "ISOLATED BANKS",
    title: "Per-Customer Hindsight Memory",
    desc: "Reads and writes memory strictly inside the authenticated customer's Hindsight bank with cross-customer provenance filtering.",
  },
  {
    icon: Terminal,
    tone: "var(--warning)",
    eyebrow: "ACCESSIBLE DEPTH",
    title: "Structured Diagnostic Replies",
    desc: "Leads with a plain-English takeaway first, followed by comparison tables, copyable commands, and clear post-step checks.",
  },
];

const PIPELINE_STEPS = [
  {
    step: "01",
    title: "Authenticate & Retrieve",
    desc: "Loads relational ticket truth records, verified environment facts (OS, device, browser), and per-customer Hindsight memory.",
  },
  {
    step: "02",
    title: "Match KB & Filter",
    desc: "Scores internal Knowledge Base articles, extracts any inline failed steps from the customer's message, and blocks prior failures.",
  },
  {
    step: "03",
    title: "Diagnose & Validate",
    desc: "Ranks root causes with Groq (`gpt-oss-120b` + automatic `gpt-oss-20b` fallback) and validates prose against repeated steps or redundant questions.",
  },
  {
    step: "04",
    title: "Persist for Next Session",
    desc: "Stores structured conversation memory, verified environment tags, and customer feedback outcomes so the next ticket picks up immediately.",
  },
];

const QUICK_PROMPTS = [
  {
    tag: "DESKTOP",
    label: "Windows 11 startup crash after sync",
    text: "My desktop app keeps crashing on startup on Windows 11 after sync. I already tried restarting and reinstalling, neither worked.",
  },
  {
    tag: "PROXY",
    label: "HTTP 429 & cookie drops after login",
    text: "Our web app throws HTTP 429 and drops session cookies behind our reverse proxy after login. Explain why and what to check next.",
  },
  {
    tag: "FOLLOW-UP",
    label: "Continue an unresolved support issue",
    text: "It is still happening today. Review what failed previously and suggest the next diagnostic check.",
  },
];

export function LandingPage({
  onGetStarted,
  onSignIn,
  onStartWithPrompt,
  onOpenPrivacy,
  onOpenTerms,
}) {
  const [idx, setIdx] = useState(0);
  const [draft, setDraft] = useState("");
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const current = STAGES[idx];

  function submitDraft(text) {
    const clean = (text ?? draft).trim();
    if (!clean) {
      onGetStarted();
      return;
    }
    if (onStartWithPrompt) {
      onStartWithPrompt(clean);
    } else {
      onGetStarted();
    }
  }

  return (
    <div style={{ background: "var(--bg)", minHeight: "100vh", display: "flex", flexDirection: "column" }}>
      {/* Sticky Top SaaS Navbar */}
      <header className="landing-nav">
        <div className="landing-nav-inner">
          <a
            href="#top"
            onClick={(e) => {
              e.preventDefault();
              window.scrollTo({ top: 0, behavior: "auto" });
            }}
            className="brand-mark"
            style={{ color: "var(--text)", textDecoration: "none" }}
          >
            <div className="brand-icon">
              <Brain size={17} />
            </div>
            <span>RecallDesk</span>
          </a>

          <nav className="landing-nav-links" aria-label="Primary sections">
            <a href="#console" className="landing-link">Console</a>
            <a href="#capabilities" className="landing-link">Capabilities</a>
            <a href="#pipeline" className="landing-link">Architecture</a>
            <a href="#security" className="landing-link">Security</a>
          </nav>

          <div className="landing-nav-actions">
            <button type="button" className="btn btn-ghost btn-sm hide-xs" onClick={onSignIn}>
              Sign In
            </button>
            <button type="button" className="btn btn-primary btn-sm" onClick={onGetStarted}>
              Get Started <ArrowRight size={14} />
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm btn-icon landing-mobile-toggle"
              onClick={() => setMobileMenuOpen((v) => !v)}
              aria-label="Toggle navigation menu"
            >
              {mobileMenuOpen ? <X size={16} /> : <Menu size={16} />}
            </button>
          </div>
        </div>

        {mobileMenuOpen && (
          <div className="landing-mobile-drawer">
            <a href="#console" className="landing-mobile-link" onClick={() => setMobileMenuOpen(false)}>Interactive Console</a>
            <a href="#capabilities" className="landing-mobile-link" onClick={() => setMobileMenuOpen(false)}>Capabilities</a>
            <a href="#pipeline" className="landing-mobile-link" onClick={() => setMobileMenuOpen(false)}>Pipeline Architecture</a>
            <a href="#security" className="landing-mobile-link" onClick={() => setMobileMenuOpen(false)}>Security &amp; Isolation</a>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8, paddingTop: 8, borderTop: "1px solid var(--border)" }}>
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => { setMobileMenuOpen(false); onSignIn(); }}>
                Sign In
              </button>
              <button type="button" className="btn btn-primary btn-sm" onClick={() => { setMobileMenuOpen(false); onGetStarted(); }}>
                Create Account
              </button>
            </div>
          </div>
        )}
      </header>

      {/* Split Asymmetric SaaS Hero */}
      <section id="top" className="saas-band-paper" style={{ borderBottom: "1px solid var(--border)" }}>
        <div className="hero-section">
          <div style={{ minWidth: 0 }}>
            <div className="hero-pill">
              <span className="live-dot" />
              Persistent Outcome Memory Platform
            </div>
            <h1 className="hero-title">
              Customer support that remembers every ticket, skipped step, and verified fix.
            </h1>
            <p className="hero-subtitle">
              RecallDesk unifies per-customer Hindsight memory banks, relational outcome tracking,
              and Knowledge Base retrieval so teams and customers never repeat failed troubleshooting.
            </p>
            <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
              <button type="button" className="btn btn-primary btn-lg" onClick={onGetStarted}>
                Create Free Account <ArrowRight size={16} />
              </button>
              <a href="#console" className="btn btn-secondary btn-lg">
                Try Support Prompt
              </a>
            </div>
            <div className="saas-hero-checks">
              <span><CheckCircle2 size={14} color="var(--success)" /> Per-customer memory isolation</span>
              <span><CheckCircle2 size={14} color="var(--success)" /> Failed solutions automatically blocked</span>
              <span><CheckCircle2 size={14} color="var(--success)" /> Grounded in internal KB playbooks</span>
            </div>
          </div>

          {/* App Window Walkthrough Card */}
          <div className="saas-window">
            <div className="saas-window-bar">
              <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
                <FileCode2 size={14} color="var(--accent)" />
                <span className="mono" style={{ fontSize: "0.74rem", fontWeight: 600, color: "var(--text)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  outcome-memory-trace.json
                </span>
              </div>
              <span className={`badge ${current.badgeClass}`}>{current.badge}</span>
            </div>

            <div className="saas-window-body">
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

              <div className="saas-trace-block saas-trace-customer">
                <div className="mono" style={{ fontSize: "0.69rem", fontWeight: 700, color: "var(--accent)", letterSpacing: "0.05em" }}>
                  CUSTOMER INPUT
                </div>
                <div style={{ marginTop: 4, fontSize: "0.88rem", color: "var(--text)", lineHeight: 1.5 }}>
                  {current.customer}
                </div>
              </div>

              <div className="saas-trace-block">
                <div className="mono" style={{ fontSize: "0.69rem", fontWeight: 700, color: "var(--text-secondary)", letterSpacing: "0.05em" }}>
                  RECALLDESK RESPONSE
                </div>
                <div style={{ marginTop: 4, fontSize: "0.88rem", color: "var(--text)", lineHeight: 1.55 }}>
                  {current.agent}
                </div>
              </div>

              <div className="saas-ledger-readout">
                <div className="mono" style={{ fontSize: "0.69rem", color: "#93C5FD", fontWeight: 600, marginBottom: 4 }}>
                  HINDSIGHT LEDGER STATE
                </div>
                <div className="mono" style={{ fontSize: "0.74rem", color: "#E5E7EB", display: "grid", gap: 3 }}>
                  <div><span style={{ color: "#9CA3AF" }}>category:</span> {current.ledger.category}</div>
                  <div><span style={{ color: "#9CA3AF" }}>verification:</span> {current.ledger.verification_status}</div>
                  <div style={{ wordBreak: "break-word" }}><span style={{ color: "#9CA3AF" }}>blocked_failed:</span> {current.ledger.blocked_steps}</div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Interactive Support Console Section */}
      <section id="console" className="saas-band-surface" style={{ borderBottom: "1px solid var(--border)" }}>
        <div className="section-container">
          <div style={{ maxWidth: 840, margin: "0 auto", display: "grid", gap: 18 }}>
            <div style={{ textAlign: "center", display: "grid", gap: 8, justifyItems: "center" }}>
              <span className="workbench-index">01 / INTERACTIVE ENTRY</span>
              <h2 style={{ fontSize: "clamp(1.45rem, 2.5vw, 1.9rem)" }}>
                Start directly with your support question
              </h2>
              <p style={{ color: "var(--text-secondary)", fontSize: "0.94rem", maxWidth: 580 }}>
                Describe what failed, include your OS or error code, or test a scenario below. Your question carries into your workspace as soon as you sign in.
              </p>
            </div>

            <form
              className="chatgpt-composer"
              onSubmit={(e) => {
                e.preventDefault();
                submitDraft(draft);
              }}
            >
              <textarea
                className="chatgpt-textarea"
                rows={2}
                placeholder="Example: My app crashes after login on Windows 11. Restarting didn't fix it..."
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    submitDraft(draft);
                  }
                }}
              />
              <div className="chatgpt-composer-bar">
                <span style={{ fontSize: "0.76rem", color: "var(--text-muted)", display: "inline-flex", alignItems: "center", gap: 6 }}>
                  <ShieldCheck size={14} color="var(--accent)" />
                  Grounded in your account history &amp; Knowledge Base
                </span>
                <button type="submit" className="chatgpt-send-btn" disabled={!draft.trim()} aria-label="Continue with question">
                  <ArrowUp size={17} />
                </button>
              </div>
            </form>

            <div className="starter-prompt-grid">
              {QUICK_PROMPTS.map((item) => (
                <button
                  key={item.tag}
                  type="button"
                  className="starter-prompt-btn"
                  onClick={() => submitDraft(item.text)}
                >
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                    <span className="mono" style={{ fontSize: "0.68rem", fontWeight: 600, color: "var(--accent)", letterSpacing: "0.06em" }}>
                      {item.tag}
                    </span>
                    <ArrowRight size={13} color="var(--text-muted)" />
                  </div>
                  <div style={{ fontSize: "0.84rem", fontWeight: 600, color: "var(--text)", lineHeight: 1.38 }}>
                    {item.label}
                  </div>
                </button>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* Capabilities Grid */}
      <section id="capabilities" className="saas-band-paper" style={{ borderBottom: "1px solid var(--border)" }}>
        <div className="section-container">
          <div style={{ display: "grid", gap: 8, maxWidth: 640 }}>
            <span className="workbench-index">02 / CORE CAPABILITIES</span>
            <h2 style={{ fontSize: "clamp(1.45rem, 2.5vw, 1.95rem)" }}>
              Engineered for memory accuracy and diagnostic depth
            </h2>
            <p style={{ color: "var(--text-secondary)", fontSize: "0.94rem" }}>
              Every component separates verified customer evidence from unconfirmed suggestions and internal documentation.
            </p>
          </div>

          <div className="feature-grid">
            {CAPABILITIES.map((cap) => {
              const Icon = cap.icon;
              return (
                <div key={cap.title} className="saas-cap-card">
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10 }}>
                    <div className="saas-cap-icon">
                      <Icon size={17} color={cap.tone} />
                    </div>
                    <span className="mono" style={{ fontSize: "0.67rem", fontWeight: 600, color: "var(--text-muted)", letterSpacing: "0.06em" }}>
                      {cap.eyebrow}
                    </span>
                  </div>
                  <h3 style={{ marginTop: 14, fontSize: "1rem" }}>{cap.title}</h3>
                  <p style={{ marginTop: 6, color: "var(--text-secondary)", fontSize: "0.87rem", lineHeight: 1.58 }}>
                    {cap.desc}
                  </p>
                </div>
              );
            })}
          </div>
        </div>
      </section>

      {/* 4-Stage Pipeline Band */}
      <section id="pipeline" className="saas-band-surface" style={{ borderBottom: "1px solid var(--border)" }}>
        <div className="section-container">
          <div style={{ display: "grid", gap: 8, maxWidth: 640 }}>
            <span className="workbench-index">03 / REQUEST PIPELINE</span>
            <h2 style={{ fontSize: "clamp(1.45rem, 2.5vw, 1.95rem)" }}>
              Four deterministic stages on every support turn
            </h2>
          </div>

          <div className="step-grid">
            {PIPELINE_STEPS.map((st) => (
              <div key={st.step} className="workbench-card">
                <span className="workbench-index">STEP {st.step}</span>
                <div style={{ fontSize: "0.96rem", fontWeight: 700, color: "var(--text)" }}>
                  {st.title}
                </div>
                <p style={{ fontSize: "0.84rem", color: "var(--text-secondary)", lineHeight: 1.56 }}>
                  {st.desc}
                </p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Dark Security & Isolation Band */}
      <section id="security" style={{ background: "var(--navy)", color: "#FFFFFF" }}>
        <div className="section-container">
          <div className="saas-security-grid">
            <div style={{ display: "grid", gap: 14 }}>
              <span className="mono" style={{ fontSize: "0.72rem", fontWeight: 600, color: "#93C5FD", letterSpacing: "0.08em" }}>
                04 / SECURITY &amp; ACCESS ISOLATION
              </span>
              <h2 style={{ color: "#FFFFFF", fontSize: "clamp(1.45rem, 2.6vw, 2rem)", lineHeight: 1.2 }}>
                Strict identity boundaries across memory, tickets, and prompts.
              </h2>
              <p style={{ color: "#9CA3AF", fontSize: "0.93rem", lineHeight: 1.65, maxWidth: 520 }}>
                Customer memory banks are scoped by authenticated account ID, API keys and secrets are scrubbed before LLM calls, and prompt-injection delimiters isolate untrusted inputs.
              </p>
              <div style={{ display: "flex", gap: 10, flexWrap: "wrap", paddingTop: 4 }}>
                <button type="button" className="btn btn-primary" onClick={onGetStarted}>
                  Open Workspace <ArrowRight size={15} />
                </button>
                <button
                  type="button"
                  className="btn btn-secondary"
                  style={{ background: "transparent", color: "#E5E7EB", borderColor: "rgba(255,255,255,0.24)" }}
                  onClick={() => onOpenPrivacy && onOpenPrivacy()}
                >
                  Read Privacy Policy
                </button>
              </div>
            </div>

            <div className="saas-security-list">
              {[
                ["HS256 JWT + scrypt", "Salted scrypt credential hashing and ownership checks on every conversation and memory endpoint."],
                ["Cross-Customer Filtering", "Memory validator drops any record lacking matching customer provenance before context assembly."],
                ["Resilient Model Routing", "Automatic fallback between primary and secondary Groq models on quota or rate-limit errors."],
                ["Idempotent Message Delivery", "Client idempotency keys prevent duplicate turns or corrupt state on unstable connections."],
              ].map(([title, desc]) => (
                <div key={title} className="saas-security-item">
                  <div style={{ display: "flex", alignItems: "center", gap: 8, fontWeight: 700, fontSize: "0.9rem", color: "#FFFFFF" }}>
                    <Database size={14} color="#60A5FA" />
                    <span>{title}</span>
                  </div>
                  <p style={{ marginTop: 4, fontSize: "0.82rem", color: "#9CA3AF", lineHeight: 1.5 }}>
                    {desc}
                  </p>
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* Structured Multi-Column SaaS Footer */}
      <footer style={{ background: "var(--surface)", borderTop: "1px solid var(--border)", marginTop: "auto" }}>
        <div className="section-container" style={{ paddingTop: 32, paddingBottom: 28 }}>
          <div className="saas-footer-grid">
            <div style={{ display: "grid", gap: 8, alignContent: "start" }}>
              <div className="brand-mark">
                <div className="brand-icon" style={{ width: 28, height: 28 }}>
                  <Brain size={15} />
                </div>
                <span>RecallDesk</span>
              </div>
              <p style={{ fontSize: "0.82rem", color: "var(--text-secondary)", maxWidth: 290, lineHeight: 1.55 }}>
                Outcome-aware customer support workspace built with persistent customer memory and Knowledge Base grounding.
              </p>
            </div>

            <div className="saas-footer-col">
              <div className="mono saas-footer-heading">PLATFORM</div>
              <a href="#console" className="saas-footer-link">Support Console</a>
              <a href="#capabilities" className="saas-footer-link">Capabilities</a>
              <a href="#pipeline" className="saas-footer-link">Architecture</a>
            </div>

            <div className="saas-footer-col">
              <div className="mono saas-footer-heading">ACCOUNT &amp; LEGAL</div>
              <button type="button" className="saas-footer-btn" onClick={onSignIn}>Sign In</button>
              <a
                href="/privacy"
                className="saas-footer-link"
                onClick={(e) => {
                  if (onOpenPrivacy) {
                    e.preventDefault();
                    onOpenPrivacy();
                  }
                }}
              >
                Privacy Policy
              </a>
              <a
                href="/terms"
                className="saas-footer-link"
                onClick={(e) => {
                  if (onOpenTerms) {
                    e.preventDefault();
                    onOpenTerms();
                  }
                }}
              >
                Terms &amp; Conditions
              </a>
            </div>
          </div>

          <div style={{ marginTop: 24, paddingTop: 16, borderTop: "1px solid var(--border)", display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 10, fontSize: "0.78rem", color: "var(--text-muted)" }}>
            <span>RecallDesk Customer Support Platform</span>
            <span>Per-Account Memory Isolation</span>
          </div>
        </div>
      </footer>
    </div>
  );
}
