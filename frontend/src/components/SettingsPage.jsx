import React, { useCallback, useEffect, useState } from "react";
import { KeyRound, Moon, Plus, Save, Shield, Sun, Trash2, User, X } from "lucide-react";
import { api } from "../api/client";
import { useAuth } from "../context/AuthContext";
import { useTheme } from "../context/ThemeContext";
import { useToast } from "../context/ToastContext";
import { ConfirmDialog, LoadingSkeleton } from "./ui/Primitives";

export function SettingsPage({ onOpenPrivacy, onOpenTerms }) {
  const { user, isAdmin, updateUserLocal } = useAuth();
  const { theme, setTheme } = useTheme();
  const { addToast } = useToast();

  const [tab, setTab] = useState("account"); // account | security | ai | privacy
  const [loading, setLoading] = useState(true);
  const [wsSettings, setWsSettings] = useState(null);
  const [profile, setProfile] = useState(null);

  const [fullName, setFullName] = useState(user?.full_name || "");
  const [prefStyle, setPrefStyle] = useState("concise_step_by_step");
  const [constraints, setConstraints] = useState([]);
  const [newConstraint, setNewConstraint] = useState("");
  const [pwForm, setPwForm] = useState({ current: "", next: "" });
  const [confirmClearOpen, setConfirmClearOpen] = useState(false);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const ws = await api.getSettings();
      setWsSettings(ws);
      if (!isAdmin) {
        const prof = await api.getMyProfile();
        setProfile(prof);
        setFullName(prof.full_name);
        setPrefStyle(prof.preferences?.communication_style || "concise_step_by_step");
        setConstraints(prof.constraints || []);
      }
    } catch (err) {
      addToast(err.message || "Failed to load settings", "error");
    } finally {
      setLoading(false);
    }
  }, [isAdmin, addToast]);

  useEffect(() => {
    load();
  }, [load]);

  async function handleSaveAccount(e) {
    e.preventDefault();
    setSaving(true);
    try {
      await api.updateAccount({ full_name: fullName.trim() });
      updateUserLocal?.({ full_name: fullName.trim() });
      if (!isAdmin && profile) {
        await api.updateMyPreferences({
          preferences: { ...(profile.preferences || {}), communication_style: prefStyle },
          constraints,
        });
      }
      addToast("Account and preferences updated", "success");
    } catch (err) {
      addToast(err.message || "Failed to save account", "error");
    } finally {
      setSaving(false);
    }
  }

  async function handlePasswordChange(e) {
    e.preventDefault();
    setSaving(true);
    try {
      await api.changePassword({ current_password: pwForm.current, new_password: pwForm.next });
      setPwForm({ current: "", next: "" });
      addToast("Password changed successfully", "success");
    } catch (err) {
      addToast(err.message || "Password change failed", "error");
    } finally {
      setSaving(false);
    }
  }

  async function handleSaveWorkspace(e) {
    e.preventDefault();
    setSaving(true);
    try {
      const updated = await api.updateSettings({
        workspace_name: wsSettings.workspace_name,
        default_reflection_on_complex: wsSettings.default_reflection_on_complex,
        notifications_enabled: wsSettings.notifications_enabled,
      });
      setWsSettings(updated);
      addToast("Workspace settings saved", "success");
    } catch (err) {
      addToast(err.message || "Could not update workspace settings", "error");
    } finally {
      setSaving(false);
    }
  }

  async function handleDeleteData() {
    setSaving(true);
    try {
      await api.deleteMyData();
      setConfirmClearOpen(false);
      addToast("Operational conversation history cleared", "success");
      load();
    } catch (err) {
      addToast(err.message || "Failed to clear history", "error");
    } finally {
      setSaving(false);
    }
  }

  if (loading) return <LoadingSkeleton rows={3} height={90} />;

  return (
    <div style={{ maxWidth: 820, width: "100%", margin: "0 auto", display: "grid", gap: 18 }}>
      <div style={{ display: "flex", alignItems: "flex-end", justifyContent: "space-between", flexWrap: "wrap", gap: 12 }}>
        <div>
          <h3 style={{ fontSize: "1.2rem", fontWeight: 700, letterSpacing: "-0.02em" }}>Account & Workspace Settings</h3>
          <p style={{ fontSize: "0.84rem", color: "var(--text-secondary)", marginTop: 3 }}>
            Manage your profile, communication preferences, security credentials, and RecallDesk memory behavior.
          </p>
        </div>
        <span className="badge badge-neutral" style={{ textTransform: "capitalize" }}>
          {user?.role || "customer"} account
        </span>
      </div>

      <div className="card" style={{ padding: 6, display: "inline-flex", gap: 6, flexWrap: "wrap", width: "fit-content" }}>
        {[
          ["account", "Account & Profile", User],
          ["appearance", "Appearance", theme === "dark" ? Moon : Sun],
          ["security", "Security & Privacy", KeyRound],
          ["ai", "AI & Memory", Shield],
        ].map(([k, lbl, Icon]) => (
          <button key={k} type="button" className={`btn btn-sm ${tab === k ? "btn-primary" : "btn-ghost"}`} onClick={() => setTab(k)}>
            <Icon size={14} /> {lbl}
          </button>
        ))}
      </div>

      {tab === "appearance" && (
        <div className="card" style={{ padding: 24, width: "100%", display: "grid", gap: 16 }}>
          <div style={{ paddingBottom: 12, borderBottom: "1px solid var(--border)" }}>
            <h3 style={{ fontSize: "1.02rem" }}>Appearance &amp; Theme</h3>
            <p style={{ fontSize: "0.8rem", color: "var(--text-secondary)", marginTop: 3 }}>
              Switch between refined Light mode and high-contrast Dark mode across every RecallDesk screen.
            </p>
          </div>
          <div className="two-col" style={{ gap: 14 }}>
            <button
              type="button"
              className="card"
              onClick={() => setTheme("light")}
              style={{
                padding: 16,
                textAlign: "left",
                cursor: "pointer",
                borderColor: theme === "light" ? "var(--accent)" : "var(--border)",
                background: theme === "light" ? "var(--accent-light)" : "var(--surface)",
                display: "grid",
                gap: 6,
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 8, fontWeight: 700 }}>
                <Sun size={16} /> Light Mode {theme === "light" && <span className="badge badge-accent">Active</span>}
              </div>
              <div style={{ fontSize: "0.8rem", color: "var(--text-secondary)" }}>
                Crisp `#F8FAFC` workspace canvas with clean elevated surfaces.
              </div>
            </button>
            <button
              type="button"
              className="card"
              onClick={() => setTheme("dark")}
              style={{
                padding: 16,
                textAlign: "left",
                cursor: "pointer",
                borderColor: theme === "dark" ? "var(--accent)" : "var(--border)",
                background: theme === "dark" ? "var(--accent-light)" : "var(--surface)",
                display: "grid",
                gap: 6,
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 8, fontWeight: 700 }}>
                <Moon size={16} /> Dark Mode {theme === "dark" && <span className="badge badge-accent">Active</span>}
              </div>
              <div style={{ fontSize: "0.8rem", color: "var(--text-secondary)" }}>
                Deep slate workspace designed for low-light support operations.
              </div>
            </button>
          </div>
        </div>
      )}

      {tab === "account" && (
        <form className="card" style={{ padding: 24, width: "100%", display: "grid", gap: 18 }} onSubmit={handleSaveAccount}>
          <div style={{ paddingBottom: 14, borderBottom: "1px solid var(--border)" }}>
            <h3 style={{ fontSize: "1.02rem" }}>Profile & Support Preferences</h3>
            <p style={{ fontSize: "0.8rem", color: "var(--text-secondary)", marginTop: 3 }}>
              RecallDesk personalizes every response using your saved communication preferences and constraints.
            </p>
          </div>

          <div className="two-col" style={{ gap: 14 }}>
            <label style={{ display: "grid", gap: 6, fontSize: "0.84rem", fontWeight: 600 }}>
              Full Name
              <input className="input" required minLength={2} value={fullName} onChange={(e) => setFullName(e.target.value)} />
            </label>
            <div style={{ display: "grid", gap: 6, fontSize: "0.84rem", fontWeight: 600 }}>
              <span>Registered Email</span>
              <div className="input" style={{ background: "var(--bg)", color: "var(--text-secondary)", display: "flex", alignItems: "center" }}>
                {user?.email || "Not set"}
              </div>
            </div>
          </div>

          {!isAdmin && (
            <>
              <label style={{ display: "grid", gap: 6, fontSize: "0.84rem", fontWeight: 600 }}>
                Preferred Communication Style
                <select className="select" value={prefStyle} onChange={(e) => setPrefStyle(e.target.value)}>
                  <option value="concise_step_by_step">Concise Step-by-Step</option>
                  <option value="technical_details">Technical Diagnostics</option>
                  <option value="standard">Standard</option>
                </select>
              </label>

              <div>
                <div style={{ fontSize: "0.84rem", fontWeight: 600, marginBottom: 6 }}>Customer Constraints</div>
                <div style={{ display: "flex", gap: 8 }}>
                  <input className="input" placeholder="Add constraint (e.g., No SMS codes)" value={newConstraint} onChange={(e) => setNewConstraint(e.target.value)} />
                  <button
                    type="button"
                    className="btn btn-secondary"
                    style={{ flexShrink: 0 }}
                    onClick={() => {
                      const val = newConstraint.trim();
                      if (val && !constraints.includes(val)) setConstraints((p) => [...p, val]);
                      setNewConstraint("");
                    }}
                  >
                    <Plus size={14} /> Add
                  </button>
                </div>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginTop: 10 }}>
                  {constraints.map((c, idx) => (
                    <span key={idx} className="badge badge-warning">
                      {c}
                      <button type="button" onClick={() => setConstraints((p) => p.filter((_, i) => i !== idx))} style={{ border: "none", background: "transparent", cursor: "pointer", padding: 0, display: "inline-flex" }}>
                        <X size={12} />
                      </button>
                    </span>
                  ))}
                </div>
              </div>
            </>
          )}

          <div style={{ paddingTop: 6, borderTop: "1px solid var(--border)", display: "flex", justifyContent: "flex-end" }}>
            <button type="submit" className="btn btn-primary" disabled={saving}>
              <Save size={14} /> {saving ? "Saving..." : "Save Profile"}
            </button>
          </div>
        </form>
      )}

      {tab === "security" && (
        <div style={{ display: "grid", gap: 18, width: "100%" }}>
          <form className="card" style={{ padding: 24, display: "grid", gap: 14 }} onSubmit={handlePasswordChange}>
            <div style={{ paddingBottom: 12, borderBottom: "1px solid var(--border)" }}>
              <h3 style={{ fontSize: "1.02rem" }}>Change Password</h3>
              <p style={{ fontSize: "0.8rem", color: "var(--text-secondary)", marginTop: 3 }}>
                Use a strong password of at least 8 characters to protect your support history.
              </p>
            </div>
            <div className="two-col" style={{ gap: 14 }}>
              <label style={{ display: "grid", gap: 6, fontSize: "0.84rem", fontWeight: 600 }}>
                Current Password
                <input className="input" type="password" required value={pwForm.current} onChange={(e) => setPwForm({ ...pwForm, current: e.target.value })} />
              </label>
              <label style={{ display: "grid", gap: 6, fontSize: "0.84rem", fontWeight: 600 }}>
                New Password (min 8 chars)
                <input className="input" type="password" required minLength={8} value={pwForm.next} onChange={(e) => setPwForm({ ...pwForm, next: e.target.value })} />
              </label>
            </div>
            <div style={{ paddingTop: 6, borderTop: "1px solid var(--border)", display: "flex", justifyContent: "flex-end" }}>
              <button type="submit" className="btn btn-primary" disabled={saving}>Update Password</button>
            </div>
          </form>

          {!isAdmin && (
            <div className="card" style={{ padding: 24, borderColor: "var(--error-border)", display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 14 }}>
              <div>
                <h3 style={{ fontSize: "1.02rem", color: "var(--error)" }}>Data & Privacy</h3>
                <p style={{ fontSize: "0.84rem", color: "var(--text-secondary)", marginTop: 4 }}>
                  Clear all saved conversations, issues, and verified outcome records from your profile.
                </p>
              </div>
              <button type="button" className="btn btn-danger btn-sm" onClick={() => setConfirmClearOpen(true)}>
                <Trash2 size={14} /> Clear My Support History
              </button>
            </div>
          )}
        </div>
      )}

      {tab === "ai" && wsSettings && (
        <form className="card" style={{ padding: 24, width: "100%", display: "grid", gap: 16 }} onSubmit={handleSaveWorkspace}>
          <div style={{ paddingBottom: 12, borderBottom: "1px solid var(--border)" }}>
            <h3 style={{ fontSize: "1.02rem" }}>Workspace, AI & Memory Configuration</h3>
            <p style={{ fontSize: "0.8rem", color: "var(--text-secondary)", marginTop: 3 }}>
              Active LLM model, Hindsight memory persistence, and reflection triggers for this workspace.
            </p>
          </div>
          <label style={{ display: "grid", gap: 6, fontSize: "0.84rem", fontWeight: 600 }}>
            Workspace Name
            <input className="input" disabled={!isAdmin} value={wsSettings.workspace_name} onChange={(e) => setWsSettings({ ...wsSettings, workspace_name: e.target.value })} />
          </label>
          <div style={{ display: "grid", gap: 10 }}>
            <label style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, padding: 12, borderRadius: 10, border: "1px solid var(--border)", background: "var(--bg)", fontSize: "0.85rem" }}>
              <span>Automatically trigger Hindsight reflection on multi-failure or escalated issues</span>
              <input type="checkbox" disabled={!isAdmin} checked={wsSettings.default_reflection_on_complex} onChange={(e) => setWsSettings({ ...wsSettings, default_reflection_on_complex: e.target.checked })} />
            </label>
            <label style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, padding: 12, borderRadius: 10, border: "1px solid var(--border)", background: "var(--bg)", fontSize: "0.85rem" }}>
              <span>Enable workspace status & feedback notifications</span>
              <input type="checkbox" disabled={!isAdmin} checked={wsSettings.notifications_enabled} onChange={(e) => setWsSettings({ ...wsSettings, notifications_enabled: e.target.checked })} />
            </label>
          </div>

          <div className="two-col" style={{ padding: 14, borderRadius: 10, background: "var(--bg)", border: "1px solid var(--border)", gap: 10, fontSize: "0.82rem" }}>
            <div><span style={{ color: "var(--text-secondary)" }}>Active Groq Model:</span> <strong><code>{wsSettings.groq_model}</code></strong></div>
            <div><span style={{ color: "var(--text-secondary)" }}>Hindsight Endpoint:</span> <strong><code>{wsSettings.hindsight_base_url}</code></strong></div>
            <div><span style={{ color: "var(--text-secondary)" }}>Recall Token Budget:</span> <strong><code>{wsSettings.memory_recall_max_tokens}</code></strong></div>
            <div><span style={{ color: "var(--text-secondary)" }}>Audit Retention Policy:</span> <strong><code>{wsSettings.audit_retention_days} days</code></strong></div>
          </div>

          {isAdmin && (
            <div style={{ paddingTop: 6, borderTop: "1px solid var(--border)", display: "flex", justifyContent: "flex-end" }}>
              <button type="submit" className="btn btn-primary" disabled={saving}>
                <Save size={14} /> Save Workspace Settings
              </button>
            </div>
          )}
        </form>
      )}

      <div className="card" style={{ padding: "14px 20px", display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 10 }}>
        <span style={{ fontSize: "0.84rem", color: "var(--text-secondary)" }}>Workspace Legal &amp; Compliance Documents</span>
        <div style={{ display: "flex", gap: 10 }}>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => onOpenPrivacy && onOpenPrivacy()}>
            Privacy Policy
          </button>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => onOpenTerms && onOpenTerms()}>
            Terms &amp; Conditions
          </button>
        </div>
      </div>

      <ConfirmDialog
        open={confirmClearOpen}
        title="Clear Support History"
        message="This permanently removes your relational conversations, issues, and verified outcomes. Proceed?"
        confirmLabel="Confirm Clear"
        danger
        loading={saving}
        onCancel={() => setConfirmClearOpen(false)}
        onConfirm={handleDeleteData}
      />
    </div>
  );
}
