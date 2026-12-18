import React, { useState } from "react";
import { ArrowLeft, Brain, CheckCircle2, Eye, EyeOff, Lock, Mail, ShieldCheck, User } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { useToast } from "../context/ToastContext";

export function AuthPage({ initialMode = "login", pendingPrompt = "", onBack, onOpenPrivacy, onOpenTerms }) {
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
          <h1 style={{ color: "#FFFFFF", fontSize: "2.05rem", lineHeight: 1.15, marginTop: 38, maxWidth: 440 }}>
            Support diagnostics grounded in customer history and verified outcomes.
          </h1>
          <p style={{ color: "#9CA3AF", marginTop: 12, lineHeight: 1.65, maxWidth: 440 }}>
            RecallDesk reads isolated customer memory, matches internal Knowledge Base playbooks,
            and blocks troubleshooting steps that already failed.
          </p>

          <div className="auth-ledger-card">
            <div className="mono" style={{ fontSize: "0.7rem", letterSpacing: "0.07em", color: "#93C5FD", fontWeight: 600 }}>
              CONTINUITY TRACE EXAMPLE
            </div>
            <div className="auth-ledger-row" style={{ borderLeftColor: "#F87171" }}>
              <div className="mono" style={{ fontSize: "0.7rem", color: "#FCA5A5" }}>
                SESSION 01 · OUTCOME RECORDED: FAILED
              </div>
              <div style={{ fontSize: "0.84rem", color: "#E5E7EB" }}>
                Restarted desktop sync and reset password. Issue persisted on Windows 11.
              </div>
            </div>
            <div className="auth-ledger-row" style={{ borderLeftColor: "#34D399" }}>
              <div className="mono" style={{ fontSize: "0.7rem", color: "#6EE7B7" }}>
                SESSION 02 · EFFORT SHIELD ACTIVE
              </div>
              <div style={{ fontSize: "0.84rem", color: "#F9FAFB" }}>
                Skipped failed steps automatically and routed directly to Safe Mode diagnostics.
              </div>
            </div>
          </div>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: "0.8rem", color: "#94A3B8" }}>
          <ShieldCheck size={15} color="#3B82F6" />
          <span>scrypt password hashing • HS256 JWT authorization • customer isolation</span>
        </div>
      </div>

      <div className="auth-form-pane">
        <div className="card-elevated auth-card">
          <div className="mobile-auth-brand">
            <div className="brand-icon" style={{ width: 28, height: 28 }}>
              <Brain size={15} />
            </div>
            <strong>RecallDesk</strong>
          </div>

          <button type="button" className="btn btn-ghost btn-sm" onClick={onBack} style={{ marginBottom: 12, paddingLeft: 4 }}>
            <ArrowLeft size={14} /> Back to Console
          </button>

          {pendingPrompt && (
            <div style={{ padding: "9px 11px", borderRadius: 6, background: "var(--accent-light)", border: "1px solid var(--accent-border)", fontSize: "0.8rem", marginBottom: 12, color: "var(--text)" }}>
              <strong>Queued question:</strong> {pendingPrompt}
            </div>
          )}

          <h2 style={{ fontSize: "1.4rem" }}>{mode === "login" ? "Sign in to RecallDesk" : "Create your account"}</h2>
          <p style={{ color: "var(--text-secondary)", fontSize: "0.86rem", marginTop: 4 }}>
            {mode === "login" ? "Enter your account email and password to continue." : "Initialize your isolated customer support profile."}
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

          <div style={{ marginTop: 20, paddingTop: 14, borderTop: "1px solid var(--border)", display: "flex", justifyContent: "center", flexWrap: "wrap", gap: 16, fontSize: "0.78rem", color: "var(--text-muted)" }}>
            <a href="/privacy" onClick={(e) => { if (onOpenPrivacy) { e.preventDefault(); onOpenPrivacy(); } }} style={{ color: "inherit", textDecoration: "none" }}>Privacy Policy</a>
            <a href="/terms" onClick={(e) => { if (onOpenTerms) { e.preventDefault(); onOpenTerms(); } }} style={{ color: "inherit", textDecoration: "none" }}>Terms &amp; Conditions</a>
          </div>
        </div>
      </div>
    </div>
  );
}
