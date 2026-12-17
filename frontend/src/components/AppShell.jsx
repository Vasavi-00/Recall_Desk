import React, { useEffect, useState } from "react";
import {
  Activity,
  BarChart3,
  Bell,
  BookOpen,
  Brain,
  ChevronLeft,
  ChevronRight,
  ClipboardList,
  Cpu,
  Dna,
  GitBranch,
  History,
  LayoutDashboard,
  LogOut,
  Menu,
  MessageSquare,
  Moon,
  Radar,
  Search,
  Settings,
  Sun,
  UserCheck,
  UserCog,
  Users,
  X,
} from "lucide-react";
import { api } from "../api/client";
import { useAuth } from "../context/AuthContext";
import { useTheme } from "../context/ThemeContext";
import { useRealtime } from "../context/RealtimeContext";
import { AttachmentPicker } from "./ui/AttachmentPicker";

export function AppShell({ activeTab, onSelectTab, onQuickSearch, onAttachFiles, children }) {
  const { user, isAdmin, logout } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const { events, connectionState } = useRealtime();
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [health, setHealth] = useState(null);
  const [workspaceName, setWorkspaceName] = useState("RecallDesk Production");
  const [showNotifs, setShowNotifs] = useState(false);
  const [globalQuery, setGlobalQuery] = useState("");

  useEffect(() => {
    let mounted = true;
    api.health().then((res) => mounted && setHealth(res)).catch(() => mounted && setHealth({ status: "unavailable" }));
    api.getSettings().then((s) => mounted && s?.workspace_name && setWorkspaceName(s.workspace_name)).catch(() => {});
    return () => {
      mounted = false;
    };
  }, []);

  const navGroups = [
    {
      label: "Workspace",
      items: [
        ...(isAdmin ? [{ id: "overview", label: "Overview", icon: LayoutDashboard }] : []),
        { id: "support", label: "AI Conversations", icon: MessageSquare },
        { id: "twin", label: "Customer Digital Twin", icon: UserCog },
        { id: "dna", label: "Resolution DNA", icon: Dna },
        { id: "promises", label: "Promise Ledger", icon: ClipboardList },
        { id: "replay", label: "Resolution Replay", icon: GitBranch },
        { id: "memory", label: "Memory Explorer", icon: Brain },
        { id: "conversations", label: "Ticket History", icon: History },
        { id: "knowledge", label: "Knowledge Base", icon: BookOpen },
      ],
    },
    ...(isAdmin
      ? [
          {
            label: "Operations & AI",
            items: [
              { id: "customers", label: "Customers", icon: Users },
              { id: "handoffs", label: "Human Handoffs & Sim", icon: UserCheck },
              { id: "radar", label: "Collective & Radar", icon: Radar },
              { id: "analytics", label: "Analytics & Insights", icon: BarChart3 },
              { id: "intelligence", label: "AI Intelligence Center", icon: Cpu },
            ],
          },
        ]
      : []),
    {
      label: "System",
      items: [{ id: "settings", label: "Settings", icon: Settings }],
    },
  ];

  const allItems = navGroups.flatMap((g) => g.items);
  const activeItem = allItems.find((i) => i.id === activeTab);

  const healthBadgeClass =
    health?.status === "healthy"
      ? "badge-success"
      : health?.status === "degraded"
      ? "badge-warning"
      : health?.status === "unavailable"
      ? "badge-error"
      : "badge-neutral";
  const healthText =
    health?.status === "healthy"
      ? "Connected"
      : health?.status === "degraded"
      ? "Degraded"
      : health?.status === "unavailable"
      ? "Offline"
      : "Checking";

  function handleSelect(id) {
    onSelectTab(id);
    setMobileOpen(false);
  }

  function handleSearchSubmit(e) {
    e.preventDefault();
    if (!globalQuery.trim()) return;
    if (onQuickSearch) onQuickSearch(globalQuery.trim());
    setGlobalQuery("");
  }

  const isChatView = activeTab === "support";
  return (
    <div className="app-shell">
      {mobileOpen && (
        <div
          onClick={() => setMobileOpen(false)}
          style={{ position: "fixed", inset: 0, background: "rgba(23,25,35,0.45)", zIndex: 55 }}
        />
      )}

      <aside className={`sidebar ${collapsed ? "collapsed" : ""} ${mobileOpen ? "mobile-open" : ""}`}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "2px 4px" }}>
          <div className="brand-mark">
            <div className="brand-icon">
              <Brain size={17} />
            </div>
            {!collapsed && (
              <div style={{ display: "flex", flexDirection: "column", lineHeight: 1.15 }}>
                <span style={{ fontSize: "0.98rem", fontWeight: 700 }}>RecallDesk</span>
                <span style={{ fontSize: "0.67rem", fontWeight: 600, color: "var(--text-secondary)", letterSpacing: "0.01em" }}>
                  AI Support Agent
                </span>
              </div>
            )}
          </div>
          {mobileOpen ? (
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setMobileOpen(false)} aria-label="Close sidebar">
              <X size={16} />
            </button>
          ) : (
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              style={{ padding: 5 }}
              onClick={() => setCollapsed((c) => !c)}
              aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            >
              {collapsed ? <ChevronRight size={15} /> : <ChevronLeft size={15} />}
            </button>
          )}
        </div>

        {!collapsed && (
          <div className="sidebar-workspace">
            <div style={{ minWidth: 0 }}>
              <div style={{ fontSize: "0.79rem", fontWeight: 700, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                {workspaceName}
              </div>
              <div style={{ fontSize: "0.71rem", color: "var(--text-secondary)" }}>
                {isAdmin ? "Admin Workspace" : "Customer Workspace"}
              </div>
            </div>
            <span className={`badge ${healthBadgeClass}`} style={{ fontSize: "0.68rem", padding: "2px 7px" }}>
              {healthText}
            </span>
          </div>
        )}

        <nav className="sidebar-nav" aria-label="Main navigation">
          {navGroups.map((group) => (
            <div key={group.label}>
              {!collapsed && <div className="sidebar-group-label">{group.label}</div>}
              <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
                {group.items.map((item) => {
                  const Icon = item.icon;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      className={`nav-item ${activeTab === item.id ? "active" : ""}`}
                      onClick={() => handleSelect(item.id)}
                      title={collapsed ? item.label : undefined}
                    >
                      <Icon size={16} />
                      {!collapsed && <span>{item.label}</span>}
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </nav>

        <div style={{ borderTop: "1px solid var(--border)", paddingTop: 12, display: "flex", flexDirection: "column", gap: 8 }}>
          {!collapsed && (
            <div style={{ padding: "8px 10px", borderRadius: 10, background: "var(--bg)", border: "1px solid var(--border)", display: "flex", alignItems: "center", gap: 10 }}>
              <div className="avatar-monogram">
                {(user?.full_name || "U")
                  .split(" ")
                  .map((p) => p[0])
                  .join("")
                  .slice(0, 2)
                  .toUpperCase()}
              </div>
              <div style={{ minWidth: 0, flex: 1 }}>
                <div style={{ fontSize: "0.83rem", fontWeight: 600, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {user?.full_name}
                </div>
                <div style={{ fontSize: "0.71rem", color: "var(--text-secondary)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {user?.email}
                </div>
              </div>
            </div>
          )}
          <button
            type="button"
            className="nav-item"
            onClick={logout}
            style={{ color: "var(--error)" }}
            title={collapsed ? "Sign Out" : undefined}
          >
            <LogOut size={16} />
            {!collapsed && <span>Sign Out</span>}
          </button>
        </div>
      </aside>

      <div className={isChatView ? "main-area main-area-chat" : "main-area"}>
        <header className="topbar">
          <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
            <button
              type="button"
              className="btn btn-secondary btn-sm mobile-menu-btn"
              onClick={() => setMobileOpen(true)}
              aria-label="Open menu"
            >
              <Menu size={16} />
            </button>
            <div>
              <div style={{ fontSize: "0.74rem", color: "var(--text-secondary)" }}>
                RecallDesk / <span style={{ color: "var(--text)", fontWeight: 600 }}>{activeItem?.label}</span>
              </div>
              <h2 style={{ fontSize: "1.14rem" }}>{activeItem?.label || "RecallDesk"}</h2>
            </div>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            {activeTab !== "support" && (
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => onSelectTab("support")}
              >
                <MessageSquare size={14} /> Open Support Chat
              </button>
            )}
            <form onSubmit={handleSearchSubmit} className="search-input-wrap topbar-search">
              <Search size={14} className="search-input-icon" />
              <input
                className="input search-input-field"
                style={{ paddingTop: 6, paddingBottom: 6, fontSize: "0.82rem", background: "var(--bg)" }}
                placeholder="Search conversations..."
                value={globalQuery}
                onChange={(e) => setGlobalQuery(e.target.value)}
              />
            </form>

            {onAttachFiles && (
              <AttachmentPicker
                compact
                align="right"
                direction="down"
                onAttach={onAttachFiles}
              />
            )}

            <button
              type="button"
              className="btn btn-secondary btn-sm btn-icon"
              onClick={toggleTheme}
              aria-label="Toggle Light/Dark theme"
              title={`Switch to ${theme === "dark" ? "light" : "dark"} mode`}
            >
              {theme === "dark" ? <Sun size={15} /> : <Moon size={15} />}
            </button>

            <button
              type="button"
              className={`btn btn-secondary btn-sm btn-icon ${activeTab === "settings" ? "btn-icon-active" : ""}`}
              onClick={() => onSelectTab("settings")}
              aria-label="Open Settings"
              title="Settings"
            >
              <Settings size={15} />
            </button>

            <div style={{ position: "relative" }}>
              <button
                type="button"
                className="btn btn-secondary btn-sm btn-icon"
                onClick={() => setShowNotifs((s) => !s)}
                aria-label="System notifications and health"
                title="Live Status & Events"
              >
                <Bell size={15} />
              </button>
              {showNotifs && (
                <div
                  className="card-elevated animate-in"
                  style={{ position: "absolute", right: 0, top: 38, width: 320, padding: 14, zIndex: 50, display: "grid", gap: 8, fontSize: "0.82rem" }}
                >
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", fontWeight: 700 }}>
                    <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
                      <Activity size={14} color="var(--accent)" /> Live Service &amp; Events
                    </span>
                    <span className={`badge ${connectionState === "connected" ? "badge-success" : "badge-warning"}`} style={{ fontSize: "0.68rem" }}>
                      {connectionState === "connected" ? "SSE Live" : connectionState}
                    </span>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between" }}>
                    <span style={{ color: "var(--text-secondary)" }}>Database</span>
                    <strong>{health?.components?.database?.status || "unknown"}</strong>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between" }}>
                    <span style={{ color: "var(--text-secondary)" }}>Hindsight Memory</span>
                    <strong>{health?.components?.hindsight?.status || "unknown"}</strong>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between" }}>
                    <span style={{ color: "var(--text-secondary)" }}>Groq LLM</span>
                    <strong>{health?.components?.groq?.model || "unconfigured"}</strong>
                  </div>
                  {events.length > 0 && (
                    <div style={{ borderTop: "1px solid var(--border)", paddingTop: 8, display: "grid", gap: 5 }}>
                      <div style={{ fontSize: "0.72rem", fontWeight: 700, color: "var(--text-secondary)" }}>RECENT LIVE EVENTS</div>
                      {events.slice(0, 4).map((ev, i) => (
                        <div key={ev.id || i} style={{ fontSize: "0.76rem", display: "flex", justifyContent: "space-between", gap: 6 }}>
                          <span><code>{ev.type}</code></span>
                          <span style={{ color: "var(--text-muted)" }}>{ev.customer_id || ""}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        </header>

        <main className={isChatView ? "page-content-chat" : "page-content"}>{children}</main>
      </div>
    </div>
  );
}
