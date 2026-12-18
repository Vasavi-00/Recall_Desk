import React, { useState } from "react";
import { ArrowLeft, Brain, CheckCircle2, Eye, EyeOff, Lock, Mail, ShieldCheck, User } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { useToast } from "../context/ToastContext";

const DEMO_ACCOUNTS = [
  {
    name: "RecallDesk Admin",
    role: "Support Workspace Lead",
    detail: "Support Chat, Customers, Memory Explorer & BI",
    email: "admin@recalldesk.ai",
    password: "RecallDemoAdmin1!",
  },
  {
    name: "Sarah Lee",
    role: "Returning Customer",
    detail: "Login troubleshooting history & verified password-reset failure",
    email: "sarah.lee@example.com",
    password: "RecallDemoUser1!",
  },
  {
    name: "Alex Morgan",
    role: "Enterprise Customer",
    detail: "Technical PDF upload history",
    email: "alex.morgan@example.com",
    password: "RecallDemoUser1!",
  },
];

export function AuthPage({ initialMode = "login", onBack, onOpenPrivacy, onOpenTerms }) {
  const { login, register } = useAuth();
  const { addToast } = useToast();

  const [mode, setMode] = useState(initialMode);
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(e) {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      if (mode === "login") {
        await login(email, password);
        addToast("Signed in to RecallDesk", "success");
      } else {
        await register(fullName, email, password);
        addToast("Workspace account created", "success");
      }
    } catch (err) {
      setError(err.message || "Authentication failed");
    } finally {
      setLoading(false);
    }
  }

  async function handleDemoSignIn(account) {
    setMode("login");
    setEmail(account.email);
    setPassword(account.password);
    setError("");
    setLoading(true);
    try {
      await login(account.email, account.password);
      addToast(`Signed in as ${account.name}`, "success");
    } catch (err) {
      setError(err.message || "Demo sign-in failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="auth-split">
      <div className="auth-showcase">
        <div>
          <div className="brand-mark" style={{ color: "#FFFFFF" }}>
            <div className="brand-icon">
              <Brain size={18} />
            </div>
            <span>RecallDesk</span>
          </div>
          <h1 style={{ color: "#FFFFFF", fontSize: "2.15rem", lineHeight: 1.14, marginTop: 42, maxWidth: 440 }}>
            Support diagnostics grounded in customer history and verified outcomes.
          </h1>
          <p style={{ color: "#B8BED0", marginTop: 14, lineHeight: 1.65, maxWidth: 440 }}>
            Access persistent customer memory banks, outcome-aware troubleshooting, and real-time
            resolution analytics in one cohesive workspace.
          </p>
          <div style={{ display: "grid", gap: 12, marginTop: 34, maxWidth: 420 }}>
            {[
              "Per-customer isolated Hindsight memory banks",
              "Failed-solution detection before recommendations are sent",
              "Chronological memory timelines & verified BI metrics",
            ].map((item) => (
              <div key={item} style={{ display: "flex", alignItems: "center", gap: 10, fontSize: "0.9rem", color: "#E2E5F0" }}>
                <CheckCircle2 size={16} color="#159B72" />
                <span>{item}</span>
              </div>
            ))}
          </div>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: "0.8rem", color: "#94A3B8" }}>
          <ShieldCheck size={15} color="#3B82F6" />
          <span>scrypt password hashing • HS256 JWT authorization • customer isolation</span>
        </div>
      </div>

      <div className="auth-form-pane">
        <div className="card-elevated auth-card animate-in">
          <button type="button" className="btn btn-ghost btn-sm" onClick={onBack} style={{ marginBottom: 12, paddingLeft: 4 }}>
            <ArrowLeft size={14} /> Back to Chat
          </button>

          <h2 style={{ fontSize: "1.4rem" }}>{mode === "login" ? "Sign in to RecallDesk" : "Create your account"}</h2>
          <p style={{ color: "var(--text-secondary)", fontSize: "0.86rem", marginTop: 4 }}>
            {mode === "login" ? "Enter your credentials or choose a demo workspace below." : "Initialize your isolated customer support profile."}
          </p>

          <div className="auth-tabs" role="tablist">
            <button type="button" role="tab" aria-selected={mode === "login"} className={`auth-tab ${mode === "login" ? "active" : ""}`} onClick={() => { setMode("login"); setError(""); }}>
              Sign In
            </button>
            <button type="button" role="tab" aria-selected={mode === "register"} className={`auth-tab ${mode === "register" ? "active" : ""}`} onClick={() => { setMode("register"); setError(""); }}>
              Register
            </button>
          </div>

          {error && (
            <div role="alert" style={{ padding: "10px 12px", borderRadius: 8, background: "var(--error-light)", border: "1px solid var(--error-border)", color: "var(--error)", fontSize: "0.84rem", marginBottom: 14 }}>
              {error}
            </div>
          )}

          <form onSubmit={handleSubmit} style={{ display: "grid", gap: 12 }}>
            {mode === "register" && (
              <label style={{ display: "grid", gap: 5, fontSize: "0.83rem", fontWeight: 600 }}>
                Full Name
                <div className="search-input-wrap">
                  <User size={15} className="search-input-icon" />
                  <input className="input" style={{ paddingLeft: 36 }} required minLength={2} placeholder="Maya Lin" value={fullName} onChange={(e) => setFullName(e.target.value)} />
                </div>
              </label>
            )}
            <label style={{ display: "grid", gap: 5, fontSize: "0.83rem", fontWeight: 600 }}>
              Email Address
              <div className="search-input-wrap">
                <Mail size={15} className="search-input-icon" />
                <input className="input" style={{ paddingLeft: 36 }} type="email" required placeholder="you@company.com" value={email} onChange={(e) => setEmail(e.target.value)} />
              </div>
            </label>
            <label style={{ display: "grid", gap: 5, fontSize: "0.83rem", fontWeight: 600 }}>
              Password
              <div className="search-input-wrap">
                <Lock size={15} className="search-input-icon" />
                <input className="input" style={{ paddingLeft: 36, paddingRight: 38 }} type={showPassword ? "text" : "password"} required minLength={mode === "register" ? 8 : 1} placeholder="••••••••" value={password} onChange={(e) => setPassword(e.target.value)} />
                <button type="button" onClick={() => setShowPassword((s) => !s)} aria-label="Toggle password visibility" style={{ position: "absolute", right: 10, top: "50%", transform: "translateY(-50%)", border: "none", background: "transparent", color: "var(--text-muted)", cursor: "pointer", display: "inline-flex", padding: 2 }}>
                  {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                </button>
              </div>
            </label>
            <button type="submit" className="btn btn-primary" disabled={loading}>
              {loading ? "Authenticating..." : mode === "login" ? "Sign In" : "Create Account"}
            </button>
          </form>

          <div style={{ marginTop: 20, paddingTop: 16, borderTop: "1px solid var(--border)" }}>
            <div style={{ fontSize: "0.72rem", fontWeight: 700, letterSpacing: "0.05em", color: "var(--text-muted)", marginBottom: 8 }}>
              DEMO WORKSPACES
            </div>
            <div style={{ display: "grid", gap: 8 }}>
              {DEMO_ACCOUNTS.map((acct) => (
                <button key={acct.email} type="button" disabled={loading} onClick={() => handleDemoSignIn(acct)} className="btn btn-secondary" style={{ width: "100%", justifyContent: "space-between", padding: "9px 12px", textAlign: "left", gap: 10 }}>
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div style={{ fontSize: "0.84rem", fontWeight: 700 }}>{acct.name}</div>
                    <div style={{ fontSize: "0.74rem", fontWeight: 400, color: "var(--text-secondary)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{acct.detail}</div>
                  </div>
                  <span className="badge badge-accent" style={{ flexShrink: 0 }}>{acct.role}</span>
                </button>
              ))}
            </div>
          </div>

          <div style={{ marginTop: 18, paddingTop: 12, borderTop: "1px solid var(--border)", display: "flex", justifyContent: "center", gap: 16, fontSize: "0.76rem", color: "var(--text-muted)" }}>
            <a href="/privacy" onClick={(e) => { if (onOpenPrivacy) { e.preventDefault(); onOpenPrivacy(); } }} style={{ color: "inherit", textDecoration: "none" }}>Privacy Policy</a>
            <a href="/terms" onClick={(e) => { if (onOpenTerms) { e.preventDefault(); onOpenTerms(); } }} style={{ color: "inherit", textDecoration: "none" }}>Terms &amp; Conditions</a>
          </div>
        </div>
      </div>
    </div>
  );
}
