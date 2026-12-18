import React, { useEffect, useState } from "react";
import {
  ArrowUp,
  Brain,
  CheckCircle2,
  LogIn,
  Menu,
  MessageSquare,
  Play,
  Settings,
  ShieldAlert,
  ShieldCheck,
  UserPlus,
  X,
  Zap,
} from "lucide-react";
import { AuthProvider, useAuth } from "./context/AuthContext";
import { ThemeProvider } from "./context/ThemeContext";
import { RealtimeProvider } from "./context/RealtimeContext";
import { ToastProvider, useToast } from "./context/ToastContext";
import { AuthPage } from "./components/AuthPage";
import { AppShell } from "./components/AppShell";
import { OverviewDashboard } from "./components/OverviewDashboard";
import { SupportWorkspace } from "./components/SupportWorkspace";
import { CustomerManagement } from "./components/CustomerManagement";
import { CustomerTwinPage } from "./components/CustomerTwinPage";
import { PromiseLedgerPage } from "./components/PromiseLedgerPage";
import { ResolutionReplayPage } from "./components/ResolutionReplayPage";
import { KnowledgeBasePage } from "./components/KnowledgeBasePage";
import HandoffsAndSimulatorPage from "./components/HandoffsAndSimulatorPage";
import CollectiveRadarPage from "./components/CollectiveRadarPage";
import { MemoryExplorer } from "./components/MemoryExplorer";
import { ResolutionDnaDashboard } from "./components/ResolutionDnaDashboard";
import { ConversationHistory } from "./components/ConversationHistory";
import { AdminDashboard } from "./components/AdminDashboard";
import { IntelligenceCenter } from "./components/IntelligenceCenter";
import { SettingsPage } from "./components/SettingsPage";
import { PrivacyPolicyPage, TermsConditionsPage } from "./components/LegalPages";
import { AttachmentChipList, AttachmentPicker, formatAttachmentsForPrompt } from "./components/ui/AttachmentPicker";

const SUPPORT_TOUR_STEPS = [
  {
    step: "01",
    title: "Remembers Your Full History",
    desc: "Retrieves your past tickets, OS/browser environment, and frustration level automatically.",
  },
  {
    step: "02",
    title: "Blocks Failed Solutions",
    desc: "Never suggests steps you already confirmed failed, starting directly at the next best fix.",
  },
  {
    step: "03",
    title: "Guides Step by Step",
    desc: "Responds empathetically with clear, selectable troubleshooting options instead of generic walls of text.",
  },
  {
    step: "04",
    title: "Learns Real Outcomes",
    desc: "Records whether each suggestion actually worked or failed before updating your customer memory bank.",
  },
];

function GuestChatWelcome({ onOpenAuth, onStartedWithPrompt, onOpenLegal }) {
  const { login, register } = useAuth();
  const { addToast } = useToast();

  const [draft, setDraft] = useState("");
  const [pendingPrompt, setPendingPrompt] = useState("");
  const [authModal, setAuthModal] = useState(null); // null | "login" | "register"
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [authError, setAuthError] = useState("");
  const [showGuestSettings, setShowGuestSettings] = useState(false);
  const [showTour, setShowTour] = useState(false);
  const [guestMenuOpen, setGuestMenuOpen] = useState(false);
  const [guestReplyStyle, setGuestReplyStyle] = useState(() => localStorage.getItem("rd_pref_reply_style") || "step-by-step");
  const [guestMemoryMode, setGuestMemoryMode] = useState(() => localStorage.getItem("rd_pref_memory") !== "off");

  function handleSendAttempt(text) {
    const clean = (text ?? draft).trim();
    if (!clean) return;
    setPendingPrompt(clean);
    setAuthModal("login");
  }

  async function quickDemoSignIn(demoEmail, demoPass, label) {
    setBusy(true);
    setAuthError("");
    try {
      await login(demoEmail, demoPass);
      addToast(`Signed in as ${label}`, "success");
      if (pendingPrompt) onStartedWithPrompt(pendingPrompt);
    } catch (err) {
      setAuthError(err.message || "Demo sign-in failed");
    } finally {
      setBusy(false);
    }
  }

  async function handleModalAuth(e) {
    e.preventDefault();
    setBusy(true);
    setAuthError("");
    try {
      if (authModal === "register") {
        await register(fullName, email, password);
        addToast("Account created", "success");
      } else {
        await login(email, password);
        addToast("Signed in to RecallDesk", "success");
      }
      if (pendingPrompt) onStartedWithPrompt(pendingPrompt);
    } catch (err) {
      setAuthError(err.message || "Authentication failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="guest-chatgpt-shell">
      {guestMenuOpen && (
        <div
          onClick={() => setGuestMenuOpen(false)}
          style={{ position: "fixed", inset: 0, background: "rgba(23,25,35,0.45)", zIndex: 60 }}
        />
      )}

      {/* Slim Left Sidebar */}
      <aside className={`sidebar guest-sidebar ${guestMenuOpen ? "mobile-open" : ""}`}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "2px 4px" }}>
          <div className="brand-mark">
            <div className="brand-icon">
              <Brain size={17} />
            </div>
            <div style={{ display: "flex", flexDirection: "column", lineHeight: 1.15 }}>
              <span style={{ fontSize: "0.98rem", fontWeight: 700 }}>RecallDesk</span>
              <span style={{ fontSize: "0.67rem", fontWeight: 600, color: "var(--text-secondary)" }}>Support Memory Console</span>
            </div>
          </div>
          {guestMenuOpen && (
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setGuestMenuOpen(false)} aria-label="Close menu">
              <X size={16} />
            </button>
          )}
        </div>

        <button
          type="button"
          className="btn btn-primary"
          style={{ marginTop: 14, justifyContent: "flex-start" }}
          onClick={() => setDraft("")}
        >
          <MessageSquare size={15} /> New support chat
        </button>

        <div className="sidebar-group-label" style={{ marginTop: 16 }}>Instant Live Demos</div>
        <div style={{ display: "grid", gap: 6 }}>
          <button
            type="button"
            className="guest-demo-card"
            disabled={busy}
            onClick={() => quickDemoSignIn("sarah.lee@example.com", "RecallDemoUser1!", "Sarah Lee")}
          >
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6 }}>
              <span style={{ fontSize: "0.82rem", fontWeight: 700, color: "var(--text)" }}>Sarah Lee</span>
              <span className="badge badge-accent" style={{ fontSize: "0.65rem", padding: "1px 6px" }}>Returning</span>
            </div>
            <div style={{ fontSize: "0.73rem", color: "var(--text-secondary)", marginTop: 2 }}>
              Has prior login tickets & failed password reset history
            </div>
          </button>

          <button
            type="button"
            className="guest-demo-card"
            disabled={busy}
            onClick={() => quickDemoSignIn("admin@recalldesk.ai", "RecallDemoAdmin1!", "RecallDesk Admin")}
          >
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6 }}>
              <span style={{ fontSize: "0.82rem", fontWeight: 700, color: "var(--text)" }}>Support Admin</span>
              <span className="badge badge-neutral" style={{ fontSize: "0.65rem", padding: "1px 6px" }}>Analytics</span>
            </div>
            <div style={{ fontSize: "0.73rem", color: "var(--text-secondary)", marginTop: 2 }}>
              Full customer directory, insights & AI intelligence center
            </div>
          </button>
        </div>

        <div style={{ marginTop: 16, padding: 12, borderRadius: 12, background: "var(--surface)", border: "1px solid var(--border)", display: "grid", gap: 7 }}>
          <div style={{ fontSize: "0.74rem", fontWeight: 700, color: "var(--text)", textTransform: "uppercase", letterSpacing: "0.04em" }}>
            Support Guarantees
          </div>
          <div className="sidebar-guarantee-item">
            <CheckCircle2 size={13} color="var(--success)" /> Zero repeated customer stories
          </div>
          <div className="sidebar-guarantee-item">
            <ShieldAlert size={13} color="var(--accent)" /> Skips failed troubleshooting steps
          </div>
          <div className="sidebar-guarantee-item">
            <Zap size={13} color="var(--warning)" /> Tracks real verified outcomes
          </div>
        </div>

        <div style={{ marginTop: "auto", display: "grid", gap: 8, paddingTop: 12, borderTop: "1px solid var(--border)" }}>
          <button
            type="button"
            className="nav-item"
            onClick={() => setShowGuestSettings(true)}
            style={{ marginBottom: 4 }}
          >
            <Settings size={16} />
            <span>Settings</span>
          </button>
          <button type="button" className="btn btn-primary" onClick={() => onOpenAuth("register")}>
            <UserPlus size={15} /> Sign up free
          </button>
          <button type="button" className="btn btn-secondary" onClick={() => onOpenAuth("login")}>
            <LogIn size={15} /> Log in
          </button>
        </div>
      </aside>

      {/* Main ChatGPT-Style Welcome Area */}
      <div className="main-area guest-hero-stage guest-main-stage">
        <header className="chatgpt-topbar">
          <div style={{ display: "flex", alignItems: "center", gap: 10, minWidth: 0 }}>
            <button
              type="button"
              className="btn btn-secondary btn-sm mobile-menu-btn"
              onClick={() => setGuestMenuOpen(true)}
              aria-label="Open menu"
            >
              <Menu size={16} />
            </button>
            <div className="brand-icon" style={{ width: 28, height: 28 }}>
              <Brain size={15} />
            </div>
            <strong style={{ fontSize: "0.98rem" }}>RecallDesk</strong>
            <span className="badge badge-neutral hide-xs" style={{ fontSize: "0.7rem" }}>Customer Support</span>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", marginLeft: "auto" }}>
            <button
              type="button"
              className="btn btn-ghost btn-sm hide-sm"
              onClick={() => setShowTour(true)}
            >
              How it works
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-sm hide-xs"
              onClick={() => quickDemoSignIn("sarah.lee@example.com", "RecallDemoUser1!", "Sarah Lee")}
              disabled={busy}
            >
              <Play size={13} color="var(--accent)" /> Try Sarah Lee Demo
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm btn-icon"
              onClick={() => setShowGuestSettings(true)}
              aria-label="Open Settings"
              title="Settings"
            >
              <Settings size={15} />
            </button>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => onOpenAuth("login")}>
              Log in
            </button>
            <button type="button" className="btn btn-primary btn-sm" onClick={() => onOpenAuth("register")}>
              Sign up <span className="hide-xs">for free</span>
            </button>
          </div>
        </header>

        <main className="guest-chat-center">
          <div style={{ maxWidth: 740, width: "100%", display: "flex", flexDirection: "column", alignItems: "center", gap: 24 }}>
            <div style={{ textAlign: "center", display: "flex", flexDirection: "column", alignItems: "center" }}>
              <div className="hero-pill">
                <span className="live-dot" />
                RecallDesk Support Console
              </div>
              <h1 style={{ fontSize: "clamp(1.85rem, 3.2vw, 2.35rem)", fontWeight: 800, letterSpacing: "-0.03em", lineHeight: 1.16, color: "var(--text)", marginTop: 14 }}>
                Technical support that keeps your ticket history and skips failed fixes.
              </h1>
              <p style={{ marginTop: 10, fontSize: "0.98rem", color: "var(--text-secondary)", maxWidth: 560, lineHeight: 1.6 }}>
                Share the issue, error code, or device. RecallDesk checks your prior troubleshooting outcomes, environment context, and Knowledge Base playbooks before suggesting the next step.
              </p>
            </div>

            <form
              className="chatgpt-composer"
              style={{ width: "100%" }}
              onSubmit={(e) => {
                e.preventDefault();
                handleSendAttempt(draft);
              }}
            >
              <textarea
                className="chatgpt-textarea"
                rows={2}
                placeholder="Describe your issue or ask your support agent..."
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    handleSendAttempt(draft);
                  }
                }}
              />
              <div className="chatgpt-composer-bar">
                <span style={{ fontSize: "0.76rem", color: "var(--text-muted)", display: "inline-flex", alignItems: "center", gap: 8 }}>
                  <AttachmentPicker
                    direction="up"
                    align="left"
                    onAttach={(items) => {
                      const summary = formatAttachmentsForPrompt(items);
                      if (summary) {
                        setDraft((prev) => (prev ? `${prev}\n\n${summary}` : summary));
                      }
                    }}
                  />
                  <span style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
                    <ShieldCheck size={14} color="var(--accent)" /> Customer-isolated memory
                  </span>
                </span>
                <button type="submit" className="chatgpt-send-btn" disabled={!draft.trim()} aria-label="Send message">
                  <ArrowUp size={17} />
                </button>
              </div>
            </form>
            <footer style={{ marginTop: 4, display: "flex", alignItems: "center", justifyContent: "center", gap: 18, flexWrap: "wrap", fontSize: "0.78rem", color: "var(--text-muted)" }}>
              <a
                href="/privacy"
                onClick={(e) => {
                  e.preventDefault();
                  onOpenLegal("privacy");
                }}
                style={{ color: "inherit", textDecoration: "none", fontWeight: 500 }}
              >
                Privacy Policy
              </a>
              <span aria-hidden="true">•</span>
              <a
                href="/terms"
                onClick={(e) => {
                  e.preventDefault();
                  onOpenLegal("terms");
                }}
                style={{ color: "inherit", textDecoration: "none", fontWeight: 500 }}
              >
                Terms &amp; Conditions
              </a>
            </footer>
          </div>
        </main>
      </div>

      {showTour && (
        <div className="modal-backdrop" onClick={() => setShowTour(false)}>
          <div className="card-elevated modal-card animate-in" style={{ maxWidth: 560, width: "92%" }} onClick={(e) => e.stopPropagation()}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 14 }}>
              <div>
                <h3 style={{ fontSize: "1.12rem" }}>How RecallDesk Support Memory Works</h3>
                <p style={{ fontSize: "0.8rem", color: "var(--text-secondary)", marginTop: 2 }}>
                  Built to replace repetitive support chatbots with outcome-aware continuity.
                </p>
              </div>
              <button type="button" className="btn btn-ghost btn-sm btn-icon" onClick={() => setShowTour(false)} aria-label="Close">
                <X size={16} />
              </button>
            </div>
            <div style={{ display: "grid", gap: 10 }}>
              {SUPPORT_TOUR_STEPS.map((s) => (
                <div key={s.step} style={{ display: "flex", gap: 12, padding: 12, borderRadius: 10, border: "1px solid var(--border)", background: "var(--bg)" }}>
                  <span style={{ fontSize: "0.75rem", fontWeight: 700, color: "var(--accent)", paddingTop: 2 }}>{s.step}</span>
                  <div>
                    <div style={{ fontSize: "0.86rem", fontWeight: 700 }}>{s.title}</div>
                    <div style={{ fontSize: "0.8rem", color: "var(--text-secondary)", marginTop: 2 }}>{s.desc}</div>
                  </div>
                </div>
              ))}
            </div>
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 16 }}>
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => setShowTour(false)}>Close</button>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={busy}
                onClick={() => {
                  setShowTour(false);
                  quickDemoSignIn("sarah.lee@example.com", "RecallDemoUser1!", "Sarah Lee");
                }}
              >
                <Play size={13} /> Try Sarah Lee Demo
              </button>
            </div>
          </div>
        </div>
      )}

      {authModal && (
        <div className="modal-backdrop" onClick={() => setAuthModal(null)}>
          <div className="modal-card animate-in" style={{ maxWidth: 430, width: "92%" }} onClick={(e) => e.stopPropagation()}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
              <h3 style={{ fontSize: "1.12rem" }}>
                {authModal === "register" ? "Create your RecallDesk account" : "Sign in to start chatting"}
              </h3>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setAuthModal(null)}>
                <X size={16} />
              </button>
            </div>
            {pendingPrompt && (
              <div style={{ padding: "8px 10px", borderRadius: 8, background: "var(--accent-light)", fontSize: "0.8rem", marginBottom: 12 }}>
                <strong>Ready to send:</strong> "{pendingPrompt}"
              </div>
            )}

            <div style={{ display: "grid", gap: 8, marginBottom: 14 }}>
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy}
                onClick={() => quickDemoSignIn("sarah.lee@example.com", "RecallDemoUser1!", "Sarah Lee")}
              >
                <Play size={14} /> Instant Demo: Continue as Sarah Lee
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={busy}
                onClick={() => quickDemoSignIn("admin@recalldesk.ai", "RecallDemoAdmin1!", "RecallDesk Admin")}
              >
                Continue as Support Admin
              </button>
            </div>

            <div style={{ textAlign: "center", fontSize: "0.75rem", color: "var(--text-muted)", marginBottom: 12 }}>
              or {authModal === "register" ? "register" : "sign in"} with email
            </div>

            <form onSubmit={handleModalAuth} style={{ display: "grid", gap: 10 }}>
              {authModal === "register" && (
                <input
                  className="input"
                  placeholder="Full name"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  required
                />
              )}
              <input
                className="input"
                type="email"
                placeholder="Email address"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
              <input
                className="input"
                type="password"
                placeholder="Password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
              {authError && <div style={{ fontSize: "0.8rem", color: "var(--error)" }}>{authError}</div>}
              <button type="submit" className="btn btn-secondary" disabled={busy}>
                {busy ? "Signing in..." : authModal === "register" ? "Create Account & Send" : "Log in & Send"}
              </button>
            </form>

            <div style={{ marginTop: 12, textAlign: "center", fontSize: "0.8rem", color: "var(--text-secondary)" }}>
              {authModal === "register" ? (
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => setAuthModal("login")}>
                  Already have an account? Log in
                </button>
              ) : (
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => setAuthModal("register")}>
                  New user? Create a free account
                </button>
              )}
            </div>
          </div>
        </div>
      )}
      {showGuestSettings && (
        <div className="modal-backdrop" onClick={() => setShowGuestSettings(false)}>
          <div className="card-elevated modal-card animate-in" style={{ maxWidth: 460 }} onClick={(e) => e.stopPropagation()}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 14 }}>
              <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                <div className="brand-icon" style={{ width: 30, height: 30 }}>
                  <Settings size={15} />
                </div>
                <div>
                  <h3 style={{ fontSize: "1.02rem" }}>Preferences & Settings</h3>
                  <p style={{ fontSize: "0.78rem", color: "var(--text-secondary)" }}>Customize how RecallDesk guides your support session</p>
                </div>
              </div>
              <button type="button" className="btn btn-ghost btn-sm btn-icon" onClick={() => setShowGuestSettings(false)} aria-label="Close settings">
                <X size={16} />
              </button>
            </div>

            <div style={{ display: "grid", gap: 14 }}>
              <div>
                <label style={{ display: "block", fontSize: "0.8rem", fontWeight: 600, marginBottom: 6 }}>Response Format</label>
                <select
                  className="select"
                  value={guestReplyStyle}
                  onChange={(e) => {
                    setGuestReplyStyle(e.target.value);
                    localStorage.setItem("rd_pref_reply_style", e.target.value);
                  }}
                >
                  <option value="step-by-step">Step-by-step guided options (Recommended)</option>
                  <option value="concise">Ultra-concise direct steps</option>
                  <option value="detailed">Detailed technical breakdown</option>
                </select>
              </div>

              <label style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, padding: 12, borderRadius: 10, border: "1px solid var(--border)", background: "var(--bg)", cursor: "pointer" }}>
                <div>
                  <div style={{ fontSize: "0.84rem", fontWeight: 600 }}>Persistent Customer Memory</div>
                  <div style={{ fontSize: "0.76rem", color: "var(--text-secondary)" }}>Recall past tickets, OS/browser context, and failed fixes</div>
                </div>
                <input
                  type="checkbox"
                  checked={guestMemoryMode}
                  onChange={(e) => {
                    setGuestMemoryMode(e.target.checked);
                    localStorage.setItem("rd_pref_memory", e.target.checked ? "on" : "off");
                  }}
                />
              </label>

              <div style={{ padding: 12, borderRadius: 10, background: "var(--accent-light)", border: "1px solid var(--accent-border)", display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10 }}>
                <div style={{ fontSize: "0.8rem", color: "var(--text)" }}>
                  Sign in for full account security, password management, and data export/deletion settings.
                </div>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={() => {
                    setShowGuestSettings(false);
                    onOpenAuth("login");
                  }}
                >
                  Log in
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function RecallDeskRouter() {
  const { isAuthenticated, isAdmin } = useAuth();
  const [publicView, setPublicView] = useState("chat"); // chat | login | register
  const [legalRoute, setLegalRoute] = useState(() => {
    if (typeof window === "undefined") return null;
    const p = window.location.pathname.toLowerCase();
    if (p === "/privacy" || p === "/privacy-policy") return "privacy";
    if (p === "/terms" || p === "/terms-and-conditions") return "terms";
    return null;
  });
  const [activeTab, setActiveTab] = useState("support");
  const [selectedConvId, setSelectedConvId] = useState(null);
  const [selectedCustomerId, setSelectedCustomerId] = useState(null);
  const [historySearch, setHistorySearch] = useState("");
  const [initialAutoPrompt, setInitialAutoPrompt] = useState("");
  const [pendingAttachments, setPendingAttachments] = useState([]);

  useEffect(() => {
    if (isAuthenticated) {
      setActiveTab("support");
    }
  }, [isAuthenticated]);

  useEffect(() => {
    function syncFromLocation() {
      const p = window.location.pathname.toLowerCase();
      if (p === "/privacy" || p === "/privacy-policy") setLegalRoute("privacy");
      else if (p === "/terms" || p === "/terms-and-conditions") setLegalRoute("terms");
      else setLegalRoute(null);
    }
    window.addEventListener("popstate", syncFromLocation);
    return () => window.removeEventListener("popstate", syncFromLocation);
  }, []);

  function navigateLegal(route) {
    setLegalRoute(route);
    if (typeof window !== "undefined") {
      const nextUrl = route === "privacy" ? "/privacy" : route === "terms" ? "/terms" : "/";
      window.history.pushState({}, "", nextUrl);
      window.scrollTo(0, 0);
    }
  }

  if (legalRoute === "privacy") {
    return <PrivacyPolicyPage onBack={() => navigateLegal(null)} onOpenTerms={() => navigateLegal("terms")} />;
  }
  if (legalRoute === "terms") {
    return <TermsConditionsPage onBack={() => navigateLegal(null)} onOpenPrivacy={() => navigateLegal("privacy")} />;
  }

  if (!isAuthenticated) {
    if (publicView === "login" || publicView === "register") {
      return (
        <AuthPage
          initialMode={publicView}
          onBack={() => setPublicView("chat")}
          onOpenPrivacy={() => navigateLegal("privacy")}
          onOpenTerms={() => navigateLegal("terms")}
        />
      );
    }
    return (
      <GuestChatWelcome
        onOpenAuth={(mode) => setPublicView(mode)}
        onStartedWithPrompt={(promptText) => setInitialAutoPrompt(promptText)}
        onOpenLegal={(route) => navigateLegal(route)}
      />
    );
  }

  function openConversationInWorkspace(convId) {
    setSelectedConvId(convId);
    setActiveTab("support");
  }

  function openChatForCustomer(custId) {
    setSelectedCustomerId(custId);
    setSelectedConvId(null);
    setActiveTab("support");
  }

  function exploreMemoryForCustomer(custId) {
    setSelectedCustomerId(custId);
    setActiveTab("memory");
  }

  function handleQuickSearch(q) {
    setHistorySearch(q);
    setActiveTab("conversations");
  }

  function handleTopbarAttach(items) {
    if (!items || items.length === 0) return;
    setPendingAttachments((prev) => [...prev, ...items]);
    setActiveTab("support");
  }

  return (
    <AppShell
      activeTab={activeTab}
      onSelectTab={setActiveTab}
      onQuickSearch={handleQuickSearch}
      onAttachFiles={handleTopbarAttach}
    >
      {activeTab === "overview" && isAdmin && (
        <OverviewDashboard onNavigate={setActiveTab} onOpenConversation={openConversationInWorkspace} />
      )}
      {activeTab === "support" && (
        <SupportWorkspace
          initialConversationId={selectedConvId}
          initialCustomerId={selectedCustomerId}
          initialPrompt={initialAutoPrompt}
          onConsumeInitialPrompt={() => setInitialAutoPrompt("")}
          pendingAttachments={pendingAttachments}
          onConsumePendingAttachments={() => setPendingAttachments([])}
        />
      )}
      {activeTab === "twin" && <CustomerTwinPage />}
      {activeTab === "promises" && <PromiseLedgerPage />}
      {activeTab === "replay" && <ResolutionReplayPage />}
      {activeTab === "knowledge" && <KnowledgeBasePage />}
      {activeTab === "customers" && isAdmin && (
        <CustomerManagement
          onOpenChatForCustomer={openChatForCustomer}
          onExploreMemoryForCustomer={exploreMemoryForCustomer}
        />
      )}
      {activeTab === "handoffs" && isAdmin && (
        <HandoffsAndSimulatorPage onOpenConversation={(cid) => openConversationInWorkspace(cid)} />
      )}
      {activeTab === "radar" && isAdmin && <CollectiveRadarPage />}
      {activeTab === "dna" && (
        <ResolutionDnaDashboard
          initialCustomerId={selectedCustomerId}
          onOpenConversation={openConversationInWorkspace}
        />
      )}
      {activeTab === "memory" && <MemoryExplorer initialCustomerId={selectedCustomerId} />}
      {activeTab === "conversations" && (
        <ConversationHistory initialSearch={historySearch} onOpenInWorkspace={openConversationInWorkspace} />
      )}
      {activeTab === "analytics" && isAdmin && <AdminDashboard />}
      {activeTab === "intelligence" && isAdmin && <IntelligenceCenter />}
      {activeTab === "settings" && (
        <SettingsPage onOpenPrivacy={() => navigateLegal("privacy")} onOpenTerms={() => navigateLegal("terms")} />
      )}
    </AppShell>
  );
}

export default function App() {
  return (
    <ThemeProvider>
      <ToastProvider>
        <AuthProvider>
          <RealtimeProvider>
            <RecallDeskRouter />
          </RealtimeProvider>
        </AuthProvider>
      </ToastProvider>
    </ThemeProvider>
  );
}
