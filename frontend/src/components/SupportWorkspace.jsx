import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowUp,
  Brain,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Copy,
  HelpCircle,
  History,
  Loader2,
  MessageSquare,
  Monitor,
  PanelRightClose,
  PanelRightOpen,
  Pencil,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldAlert,
  Sparkles,
  Square,
  User,
  UserCheck,
  XCircle,
} from "lucide-react";
import { api } from "../api/client";
import { useAuth } from "../context/AuthContext";
import { useRealtime } from "../context/RealtimeContext";
import { useToast } from "../context/ToastContext";
import { EmptyState, LoadingSkeleton, OutcomeBadge } from "./ui/Primitives";
import { MarkdownMessage } from "./ui/MarkdownMessage";
import { AttachmentChipList, AttachmentPicker, formatAttachmentsForPrompt } from "./ui/AttachmentPicker";
import { VoiceInputButton } from "./ui/VoiceInputButton";

const FEEDBACK_OPTIONS = [
  { key: "not_tried", label: "Not tried yet", icon: HelpCircle },
  { key: "attempted", label: "Attempted", icon: Sparkles },
  { key: "temporarily_successful", label: "Worked Temporarily", icon: AlertTriangle },
  { key: "failed", label: "Confirmed Failed", icon: XCircle },
  { key: "successful", label: "Confirmed Worked", icon: CheckCircle2 },
  { key: "needs_more_help", label: "Need Help", icon: AlertTriangle },
];

function detectClientDeviceSummary() {
  if (typeof navigator === "undefined") return "";
  const ua = navigator.userAgent || "";
  const os = /Windows NT 10/i.test(ua)
    ? "Windows 10/11"
    : /Mac OS X/i.test(ua)
    ? "macOS"
    : /Android/i.test(ua)
    ? "Android"
    : /iPhone|iPad/i.test(ua)
    ? "iOS"
    : /Linux/i.test(ua)
    ? "Linux"
    : "Desktop";
  const browser = /Edg\//i.test(ua)
    ? "Edge"
    : /Chrome\//i.test(ua)
    ? "Chrome"
    : /Firefox\//i.test(ua)
    ? "Firefox"
    : /Safari\//i.test(ua)
    ? "Safari"
    : "Browser";
  return `[Environment: ${os}, ${browser}] `;
}

export function SupportWorkspace({
  initialConversationId = null,
  initialCustomerId = null,
  initialPrompt = "",
  onConsumeInitialPrompt,
  pendingAttachments = [],
  onConsumePendingAttachments,
}) {
  const { user, isAdmin } = useAuth();
  const { addToast } = useToast();
  const { subscribe } = useRealtime();

  // Drawer toggles (ChatGPT-clean default: focused chat first, drawers one click away)
  const [showTickets, setShowTickets] = useState(false);
  const [showMemory, setShowMemory] = useState(false);
  const [showDiagnostics, setShowDiagnostics] = useState(false);
  const [escalating, setEscalating] = useState(false);
  const [connectedAgentBanner, setConnectedAgentBanner] = useState("");

  // Tickets & customer state
  const [customers, setCustomers] = useState([]);
  const [selectedCustomerId, setSelectedCustomerId] = useState(initialCustomerId || user?.customer_id || "");
  const [convFilter, setConvFilter] = useState("all");
  const [convSearch, setConvSearch] = useState("");
  const [conversations, setConversations] = useState([]);
  const [loadingList, setLoadingList] = useState(true);

  // Conversation state
  const [activeConvId, setActiveConvId] = useState(initialConversationId);
  const [activeConvMeta, setActiveConvMeta] = useState(null);
  const [messages, setMessages] = useState([]);
  const [recommendationsById, setRecommendationsById] = useState({});
  const [loadingThread, setLoadingThread] = useState(false);
  const [input, setInput] = useState("");
  const [attachments, setAttachments] = useState([]);
  const [forceReflection, setForceReflection] = useState(false);
  const [sending, setSending] = useState(false);
  const [streamStatus, setStreamStatus] = useState("");
  const [submittingFb, setSubmittingFb] = useState(null);
  const [statementDrafts, setStatementDrafts] = useState({});
  const [expandedReasoning, setExpandedReasoning] = useState({});
  const [showNoteFor, setShowNoteFor] = useState({});
  const [copiedMsgId, setCopiedMsgId] = useState(null);
  const [editingMsgId, setEditingMsgId] = useState(null);
  const [editDraft, setEditDraft] = useState("");
  const [voiceStatus, setVoiceStatus] = useState("");
  const [error, setError] = useState("");

  // Memory state
  const [memoryPanel, setMemoryPanel] = useState(null);
  const [loadingMemory, setLoadingMemory] = useState(false);
  const endRef = useRef(null);
  const consumedPromptRef = useRef(false);
  const abortRef = useRef(null);
  const lastPromptRef = useRef("");
  const sendingRef = useRef(false);
  const pendingIdemRef = useRef("");

  useEffect(() => {
    if (initialConversationId) setActiveConvId(initialConversationId);
  }, [initialConversationId]);

  useEffect(() => {
    if (pendingAttachments && pendingAttachments.length > 0) {
      setAttachments((prev) => [...prev, ...pendingAttachments]);
      if (onConsumePendingAttachments) onConsumePendingAttachments();
    }
  }, [pendingAttachments, onConsumePendingAttachments]);

  useEffect(() => {
    if (initialCustomerId) setSelectedCustomerId(initialCustomerId);
  }, [initialCustomerId]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, sending]);

  useEffect(() => {
    if (!isAdmin) return;
    api
      .listCustomers({ status: "active", limit: 50 })
      .then((res) => {
        const items = res.items || [];
        setCustomers(items);
        if (!selectedCustomerId && items.length > 0) {
          const sarah = items.find((c) => c.bank_id === "customer-sarah-lee");
          setSelectedCustomerId((sarah || items[0]).customer_id);
        }
      })
      .catch(() => {});
  }, [isAdmin, selectedCustomerId]);

  const loadConversations = useCallback(async () => {
    setLoadingList(true);
    try {
      const statusParam = convFilter === "active" ? "unresolved" : convFilter;
      const res = await api.listConversations({
        q: convSearch,
        status: statusParam,
        customerId: isAdmin && selectedCustomerId ? selectedCustomerId : "",
        limit: 40,
      });
      setConversations(res.items || []);
    } catch {
      setConversations([]);
    } finally {
      setLoadingList(false);
    }
  }, [convSearch, convFilter, isAdmin, selectedCustomerId]);

  useEffect(() => {
    loadConversations();
  }, [loadConversations]);

  const loadMemory = useCallback(async () => {
    setLoadingMemory(true);
    try {
      const targetId = isAdmin ? selectedCustomerId : null;
      if (isAdmin && !targetId) {
        setMemoryPanel(null);
        return;
      }
      const res = targetId ? await api.getCustomerMemory(targetId, false) : await api.getMyMemory(false);
      setMemoryPanel(res);
    } catch {
      setMemoryPanel(null);
    } finally {
      setLoadingMemory(false);
    }
  }, [isAdmin, selectedCustomerId]);

  useEffect(() => {
    loadMemory();
  }, [loadMemory]);

  useEffect(() => {
    return subscribe((evt) => {
      const p = evt?.data || {};
      if (evt.type === "agent.connected") {
        if (!activeConvId || evt.conversation_id === activeConvId) {
          setConnectedAgentBanner(
            `${p.agent_name || "A support specialist"} has joined your conversation.`
          );
        }
        loadConversations();
      } else if (evt.type === "resolution.updated" || evt.type === "promise.created") {
        loadConversations();
        loadMemory();
      }
    });
  }, [subscribe, activeConvId, loadConversations, loadMemory]);

  useEffect(() => {
    let active = true;
    async function fetchThread() {
      if (!activeConvId) {
        setActiveConvMeta(null);
        setMessages([]);
        setRecommendationsById({});
        return;
      }
      setLoadingThread(true);
      setError("");
      try {
        const detail = await api.getConversation(activeConvId);
        if (!active) return;
        setActiveConvMeta(detail.conversation);
        if (isAdmin && detail.conversation?.customer_id) {
          setSelectedCustomerId(detail.conversation.customer_id);
        }
        setMessages(detail.messages || []);
        const recMap = {};
        for (const r of detail.recommendations || []) recMap[r.id] = r;
        setRecommendationsById(recMap);
      } catch (err) {
        if (active) setError(err.message || "Failed to load conversation");
      } finally {
        if (active) setLoadingThread(false);
      }
    }
    fetchThread();
    return () => {
      active = false;
    };
  }, [activeConvId, isAdmin]);

  function handleNewConversation() {
    abortRef.current?.abort();
    setActiveConvId(null);
    setActiveConvMeta(null);
    setMessages([]);
    setRecommendationsById({});
    setEditingMsgId(null);
    setEditDraft("");
    setConnectedAgentBanner("");
    setError("");
  }

  function handleStopGeneration() {
    abortRef.current?.abort();
  }

  async function handleEscalateToHuman() {
    if (!activeConvId || escalating) return;
    setEscalating(true);
    try {
      await api.createEscalation({
        conversation_id: activeConvId,
        reason: "Customer requested human specialist review from Support Chat",
        priority: mood === "critical" || mood === "frustrated" ? "high" : "normal",
      });
      addToast("Escalated to a human specialist with full Handoff DNA", "success");
    } catch (err) {
      addToast(err.message || "Failed to escalate conversation", "error");
    } finally {
      setEscalating(false);
    }
  }

  function handleCopyMessage(msgId, text) {
    if (!text) return;
    if (navigator?.clipboard?.writeText) {
      navigator.clipboard.writeText(text).catch(() => {});
    }
    setCopiedMsgId(msgId);
    addToast("Copied to clipboard", "success");
    setTimeout(() => setCopiedMsgId((prev) => (prev === msgId ? null : prev)), 1800);
  }

  function handleStartEdit(msg) {
    setEditingMsgId(msg.id);
    setEditDraft(msg.content || "");
  }

  function handleCancelEdit() {
    setEditingMsgId(null);
    setEditDraft("");
  }

  function handleSaveEdit(msgIndex) {
    const trimmed = editDraft.trim();
    if (!trimmed || sending) return;
    setEditingMsgId(null);
    setEditDraft("");
    setMessages((prev) => prev.slice(0, msgIndex));
    sendText(trimmed);
  }

  const sendText = useCallback(
    async (raw, { retryIdempotencyKey = "", currentAttachments = null } = {}) => {
      const usedAttachments = Array.isArray(currentAttachments) ? currentAttachments : attachments;
      const attachSummary = formatAttachmentsForPrompt(usedAttachments);
      const userText = (raw || "").trim();
      const trimmed = attachSummary
        ? (userText ? `${userText}\n\n${attachSummary}` : `Please analyze these attached items:\n\n${attachSummary}`)
        : userText;
      if (!trimmed || sendingRef.current) return;
      if (isAdmin && !selectedCustomerId && !activeConvId) {
        addToast("Select a customer first", "error");
        return;
      }

      sendingRef.current = true;
      const idemKey =
        retryIdempotencyKey ||
        pendingIdemRef.current ||
        `chat_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
      pendingIdemRef.current = idemKey;
      setError("");
      setSending(true);
      setStreamStatus("Checking past tickets, environment & memory...");
      lastPromptRef.current = trimmed;
      const controller = new AbortController();
      abortRef.current = controller;
      const nowIso = new Date().toISOString();
      const tempUser = {
        id: `temp_${Date.now()}`,
        sender_type: "customer",
        content: trimmed,
        created_at: nowIso,
      };
      const tempAiId = `temp_ai_${Date.now()}`;
      const tempAi = {
        id: tempAiId,
        sender_type: "ai",
        content: "",
        streaming: true,
        metadata: { is_troubleshooting: false },
        created_at: nowIso,
      };
      setMessages((prev) => [...prev, tempUser, tempAi]);
      setInput("");
      if (!Array.isArray(currentAttachments)) setAttachments([]);

      try {
        const payload = {
          message: trimmed,
          conversation_id: activeConvId,
          customer_id: isAdmin ? selectedCustomerId : undefined,
          force_reflection: forceReflection,
          idempotency_key: idemKey,
        };
        const res = await api.streamChatMessage(payload, {
          signal: controller.signal,
          onStatus: (ev) => {
            if (ev.message) setStreamStatus(ev.message);
          },
          onDelta: (chunk) => {
            if (!chunk) return;
            setStreamStatus("");
            setMessages((prev) =>
              prev.map((m) => (m.id === tempAiId ? { ...m, content: m.content + chunk } : m))
            );
          },
          onReplace: (fullText) => {
            setMessages((prev) =>
              prev.map((m) => (m.id === tempAiId ? { ...m, content: fullText } : m))
            );
          },
        });
        setActiveConvId(res.conversation_id);
        setForceReflection(false);

        const recObj = {
          id: res.recommendation_id,
          conversation_id: res.conversation_id,
          issue_id: res.issue_id,
          recommended_action: res.recommended_action,
          reason: res.reason_for_recommendation,
          blocked_failed_solutions: res.blocked_failed_solutions || [],
          confidence: res.confidence,
          clarification_required: res.clarification_required,
          status: "ai_suggested",
        };
        setRecommendationsById((prev) => ({ ...prev, [recObj.id]: recObj }));

        const aiMsg = {
          id: res.message_id,
          sender_type: "ai",
          content: res.customer_message,
          issue_category: res.issue_category,
          metadata: {
            recommendation_id: res.recommendation_id,
            is_troubleshooting: res.is_troubleshooting,
            recommended_action: res.recommended_action,
            reason_for_recommendation: res.reason_for_recommendation,
            relevant_history: res.relevant_history,
            blocked_failed_solutions: res.blocked_failed_solutions,
            prior_successful_solutions: res.prior_successful_solutions,
            missing_diagnostics: res.missing_diagnostics,
            escalation_recommended: res.escalation_recommended,
            escalation_reason: res.escalation_reason,
            confidence: res.confidence,
            memory_available: res.memory_available,
            used_reflection: res.used_reflection,
            researched_sources: res.researched_sources || [],
            knowledge_sources: res.knowledge_sources || [],
            suggested_replies: res.suggested_replies || [],
            issue_continuity: res.issue_continuity || "new_issue",
            sentiment: res.sentiment || "neutral",
            frustration_level: res.frustration_level || "calm",
            frustration_signals: res.frustration_signals || [],
            customer_environment: res.customer_environment || {},
            returning_issue_detected: Boolean(res.returning_issue_detected),
            execution_diagnostics: res.execution_diagnostics || null,
            token_usage: res.token_usage,
          },
          created_at: new Date().toISOString(),
        };
        setMessages((prev) => prev.map((m) => (m.id === tempAiId ? aiMsg : m)));
        pendingIdemRef.current = "";
        if (!res.memory_available) {
          addToast("Hindsight memory unavailable during this turn", "error");
        }
        loadConversations();
        loadMemory();
      } catch (err) {
        if (err?.name === "AbortError") {
          pendingIdemRef.current = "";
          setMessages((prev) =>
            prev.map((m) =>
              m.id === tempAiId
                ? {
                    ...m,
                    streaming: false,
                    content: m.content || "_Generation stopped by user._",
                  }
                : m
            )
          );
          addToast("Response generation stopped", "info");
        } else {
          setError(err.message || "Failed to send message");
          addToast(err.message || "AI response failed", "error");
          setMessages((prev) => prev.filter((m) => m.id !== tempUser.id && m.id !== tempAiId));
          setInput(trimmed);
        }
      } finally {
        abortRef.current = null;
        sendingRef.current = false;
        setSending(false);
        setStreamStatus("");
      }
    },
    [sending, attachments, isAdmin, selectedCustomerId, activeConvId, forceReflection, addToast, loadConversations, loadMemory]
  );

  useEffect(() => {
    if (initialPrompt && !consumedPromptRef.current && (!isAdmin || selectedCustomerId)) {
      consumedPromptRef.current = true;
      sendText(initialPrompt);
      if (onConsumeInitialPrompt) onConsumeInitialPrompt();
    }
  }, [initialPrompt, isAdmin, selectedCustomerId, sendText, onConsumeInitialPrompt]);

  async function handleFeedback(recId, outcome) {
    setSubmittingFb(recId);
    try {
      const statement = (statementDrafts[recId] || "").trim() || null;
      const res = await api.submitFeedback({
        recommendation_id: recId,
        outcome,
        customer_statement: statement,
        idempotency_key: `${recId}:${outcome}`,
      });
      setRecommendationsById((prev) => ({
        ...prev,
        [recId]: { ...prev[recId], status: outcome },
      }));
      setActiveConvMeta((prev) => (prev ? { ...prev, status: res.conversation_status } : prev));
      addToast(res.message, outcome === "failed" ? "info" : "success");
      loadConversations();
      loadMemory();
    } catch (err) {
      addToast(err.message || "Failed to record feedback", "error");
    } finally {
      setSubmittingFb(null);
    }
  }

  function handleRetryLast() {
    if (sending) return;
    const lastCust = [...messages].reverse().find((m) => m.sender_type === "customer");
    const promptToRun = (lastPromptRef.current || lastCust?.content || "").trim();
    if (!promptToRun) return;
    const lastCustIdx = messages.map((m) => m.sender_type).lastIndexOf("customer");
    if (lastCustIdx >= 0) {
      setMessages((prev) => prev.slice(0, lastCustIdx));
    }
    sendText(promptToRun);
  }

  const mood = memoryPanel?.preferences?.frustration_level || "calm";
  const envObj = memoryPanel?.preferences?.environment || {};
  const failedCount = memoryPanel?.confirmed_failures?.length || 0;
  const workedCount = memoryPanel?.confirmed_successes?.length || 0;
  const isEmptyWelcome = !loadingThread && messages.length === 0;

  const composerBox = (
    <div style={{ width: "100%", maxWidth: 740, margin: "0 auto" }}>
      {error && (
        <div style={{ marginBottom: 8, padding: "8px 12px", borderRadius: 8, background: "var(--error-light)", border: "1px solid var(--error-border)", color: "var(--error)", fontSize: "0.81rem", display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
          <span>{error}</span>
          {lastPromptRef.current && (
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => sendText(lastPromptRef.current)}>
              <RotateCcw size={12} /> Retry
            </button>
          )}
        </div>
      )}
      <form
        className="chatgpt-composer"
        style={{ width: "100%" }}
        onSubmit={(e) => {
          e.preventDefault();
          sendText(input);
        }}
      >
        <textarea
          className="chatgpt-textarea"
          rows={isEmptyWelcome ? 2 : 1}
          placeholder="Describe your issue in English or తెలుగు (or use Voice)..."
          value={input}
          disabled={sending}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              sendText(input);
            }
          }}
        />
        {voiceStatus && <div className="voice-live-bar">{voiceStatus}</div>}
        <AttachmentChipList
          attachments={attachments}
          onRemove={(id) => setAttachments((prev) => prev.filter((a) => a.id !== id))}
        />
        <div className="chatgpt-composer-bar">
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <AttachmentPicker
              disabled={sending}
              direction="up"
              align="left"
              onAttach={(items) => setAttachments((prev) => [...prev, ...items])}
            />
            <VoiceInputButton
              disabled={sending}
              enableServerFallback
              onTranscript={(spokenText) =>
                setInput((prev) => (prev ? `${prev.trimEnd()} ${spokenText}` : spokenText))
              }
              onInterimText={setVoiceStatus}
              onError={(msg) => addToast(msg, "error")}
            />
            <label className="composer-pill-toggle">
              <input type="checkbox" checked={forceReflection} onChange={(e) => setForceReflection(e.target.checked)} />
              <span>Deep reflection</span>
            </label>
            <button
              type="button"
              className="composer-pill-btn"
              onClick={() => {
                const summary = detectClientDeviceSummary();
                if (summary && !input.includes("[Environment:")) {
                  setInput((prev) => (prev ? `${summary}${prev}` : summary));
                }
              }}
            >
              <Monitor size={12} /> Attach device info
            </button>
          </div>
          {sending ? (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              style={{ padding: "6px 12px" }}
              onClick={handleStopGeneration}
              aria-label="Stop generating"
            >
              <Square size={13} /> Stop
            </button>
          ) : (
            <button type="submit" className="chatgpt-send-btn" disabled={!input.trim() && attachments.length === 0} aria-label="Send message">
              <ArrowUp size={17} />
            </button>
          )}
        </div>
      </form>
    </div>
  );

  return (
    <div className="chatgpt-shell">
      {(showTickets || showMemory) && (
        <div
          className="drawer-backdrop"
          onClick={() => {
            setShowTickets(false);
            setShowMemory(false);
          }}
        />
      )}

      {/* Optional Left Ticket List Drawer */}
      {showTickets && (
        <aside className="chatgpt-drawer chatgpt-drawer-left">
          <div style={{ padding: 12, borderBottom: "1px solid var(--border)", display: "grid", gap: 9 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
              <strong style={{ fontSize: "0.86rem" }}>Past Tickets</strong>
              <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <button type="button" className="btn btn-primary btn-sm" onClick={handleNewConversation}>
                  <Plus size={13} /> New
                </button>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm btn-icon drawer-mobile-close"
                  onClick={() => setShowTickets(false)}
                  aria-label="Close tickets drawer"
                >
                  <X size={14} />
                </button>
              </div>
            </div>
            <div className="search-input-wrap">
              <Search size={13} className="search-input-icon" />
              <input
                className="input search-input-field"
                style={{ paddingTop: 6, paddingBottom: 6, fontSize: "0.81rem" }}
                placeholder="Filter tickets..."
                value={convSearch}
                onChange={(e) => setConvSearch(e.target.value)}
              />
            </div>
            <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
              {[
                ["all", "All"],
                ["active", "Active"],
                ["resolved", "Resolved"],
              ].map(([k, lbl]) => (
                <button
                  key={k}
                  type="button"
                  className={`btn btn-sm ${convFilter === k ? "btn-primary" : "btn-ghost"}`}
                  style={{ padding: "3px 8px", fontSize: "0.73rem" }}
                  onClick={() => setConvFilter(k)}
                >
                  {lbl}
                </button>
              ))}
            </div>
          </div>

          <div className="panel-body-scroll" style={{ display: "flex", flexDirection: "column", gap: 6, padding: 10 }}>
            {loadingList ? (
              <LoadingSkeleton rows={4} height={50} />
            ) : conversations.length === 0 ? (
              <EmptyState icon={MessageSquare} title="No tickets yet" description="Start a conversation to log your first ticket." />
            ) : (
              conversations.map((c) => {
                const selected = activeConvId === c.id;
                return (
                  <button
                    key={c.id}
                    type="button"
                    onClick={() => {
                      setActiveConvId(c.id);
                      if (typeof window !== "undefined" && window.innerWidth <= 1024) {
                        setShowTickets(false);
                      }
                    }}
                    style={{
                      textAlign: "left",
                      padding: "9px 10px",
                      borderRadius: 9,
                      border: selected ? "1px solid var(--accent)" : "1px solid transparent",
                      background: selected ? "var(--accent-light)" : "transparent",
                      cursor: "pointer",
                    }}
                  >
                    <div style={{ fontWeight: 600, fontSize: "0.82rem", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                      {c.title}
                    </div>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: 4 }}>
                      <OutcomeBadge status={c.status} />
                      <span className="tabular" style={{ fontSize: "0.7rem", color: "var(--text-muted)" }}>
                        {new Date(c.updated_at).toLocaleDateString()}
                      </span>
                    </div>
                  </button>
                );
              })
            )}
          </div>
        </aside>
      )}

      {/* Main Centered ChatGPT-Style Conversation Canvas */}
      <section className="chatgpt-main">
        {/* Clean Slim Sub-Header */}
        <div className="chatgpt-subbar">
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", minWidth: 0 }}>
            <button
              type="button"
              className={`btn btn-sm ${showTickets ? "btn-primary" : "btn-secondary"}`}
              onClick={() => setShowTickets((s) => !s)}
            >
              <History size={14} /> Tickets ({conversations.length})
            </button>
            <button type="button" className="btn btn-secondary btn-sm" onClick={handleNewConversation}>
              <Plus size={14} /> New chat
            </button>
            {isAdmin && customers.length > 0 && (
              <select
                className="select"
                style={{ padding: "4px 10px", fontSize: "0.8rem", maxWidth: "min(210px, 100%)", width: "auto" }}
                value={selectedCustomerId}
                onChange={(e) => {
                  setSelectedCustomerId(e.target.value);
                  handleNewConversation();
                }}
              >
                {customers.map((c) => (
                  <option key={c.customer_id} value={c.customer_id}>
                    {c.full_name}
                  </option>
                ))}
              </select>
            )}
            {activeConvMeta && (
              <span className="hide-sm" style={{ fontSize: "0.82rem", fontWeight: 600, color: "var(--text-secondary)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                {activeConvMeta.title}
              </span>
            )}
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            {activeConvId && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={escalating}
                onClick={handleEscalateToHuman}
                title="Request a human support specialist with full Handoff DNA"
              >
                <UserCheck size={14} /> {escalating ? "Escalating..." : "Escalate"}
              </button>
            )}
            {isAdmin && (
              <button
                type="button"
                className={`btn btn-sm ${showDiagnostics ? "btn-primary" : "btn-ghost"}`}
                onClick={() => setShowDiagnostics((d) => !d)}
                title="Toggle internal AI diagnostics & reasoning (Admin only)"
              >
                <ShieldAlert size={14} /> Diagnostics
              </button>
            )}
            <button
              type="button"
              className={`btn btn-sm ${showMemory ? "btn-primary" : "btn-secondary"}`}
              onClick={() => setShowMemory((m) => !m)}
            >
              {showMemory ? <PanelRightClose size={14} /> : <PanelRightOpen size={14} />}
              <span>Memory</span>
              {(failedCount > 0 || workedCount > 0 || mood !== "calm") && (
                <span className="badge badge-accent" style={{ fontSize: "0.69rem", padding: "1px 6px" }}>
                  {mood !== "calm" ? mood : `${failedCount} blocked • ${workedCount} worked`}
                </span>
              )}
            </button>
          </div>
        </div>

        {connectedAgentBanner && (
          <div style={{ padding: "8px 18px", background: "var(--success-light)", borderBottom: "1px solid var(--success-border)", color: "var(--success)", fontSize: "0.82rem", fontWeight: 600, display: "flex", alignItems: "center", justifyContent: "space-between" }}>
            <span><UserCheck size={14} style={{ display: "inline", marginRight: 6 }} />{connectedAgentBanner}</span>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setConnectedAgentBanner("")}>Dismiss</button>
          </div>
        )}

        {/* Centered Scrollable Thread */}
        <div className="chatgpt-scroll">
          {loadingThread ? (
            <div className="chatgpt-thread">
              <LoadingSkeleton rows={3} height={74} />
            </div>
          ) : messages.length === 0 ? (
            <div className="chatgpt-empty" style={{ gap: 24 }}>
              <div style={{ textAlign: "center", display: "flex", flexDirection: "column", alignItems: "center" }}>
                <div className="hero-pill">
                  <span className="live-dot" />
                  RecallDesk Support Console
                </div>
                <h1 style={{ fontSize: "clamp(1.7rem, 2.8vw, 2.15rem)", fontWeight: 800, marginTop: 14, letterSpacing: "-0.03em", lineHeight: 1.18, color: "var(--text)" }}>
                  Describe your issue with your ticket history intact.
                </h1>
                <p style={{ marginTop: 9, color: "var(--text-secondary)", fontSize: "0.95rem", maxWidth: 560, lineHeight: 1.6 }}>
                  RecallDesk retrieves your prior troubleshooting outcomes, confirmed OS and device details, and matching Knowledge Base playbooks before suggesting the next step.
                </p>
              </div>
              {composerBox}
            </div>
          ) : (
            <div className="chatgpt-thread">
              {messages.map((m, msgIndex) => {
                const isAi = m.sender_type === "ai";
                const meta = m.metadata || {};
                const recId = meta.recommendation_id;
                const rec = recId ? recommendationsById[recId] : null;
                const recStatus = rec?.status || "ai_suggested";
                const blocked = meta.blocked_failed_solutions || [];
                const reasoningOpen = Boolean(expandedReasoning[m.id]);
                const noteOpen = Boolean(showNoteFor[recId]);
                const isLatest = messages[messages.length - 1]?.id === m.id;
                const chips = isLatest && !sending ? meta.suggested_replies || [] : [];
                const isCopied = copiedMsgId === m.id;

                if (!isAi) {
                  const isEditing = editingMsgId === m.id;
                  return (
                    <div key={m.id} className="chatgpt-user-row" style={{ flexDirection: "column", alignItems: "flex-end", gap: 4 }}>
                      {isEditing ? (
                        <div className="chatgpt-edit-box">
                          <textarea
                            className="chatgpt-textarea"
                            rows={3}
                            value={editDraft}
                            onChange={(e) => setEditDraft(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === "Enter" && !e.shiftKey) {
                                e.preventDefault();
                                handleSaveEdit(msgIndex);
                              } else if (e.key === "Escape") {
                                handleCancelEdit();
                              }
                            }}
                            autoFocus
                          />
                          <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 8 }}>
                            <button type="button" className="btn btn-secondary btn-sm" onClick={handleCancelEdit}>
                              Cancel
                            </button>
                            <button
                              type="button"
                              className="btn btn-primary btn-sm"
                              disabled={!editDraft.trim() || sending}
                              onClick={() => handleSaveEdit(msgIndex)}
                            >
                              Save & Send
                            </button>
                          </div>
                        </div>
                      ) : (
                        <>
                          <div className="chatgpt-user-pill">{m.content}</div>
                          <div className="chatgpt-msg-actions">
                            <button
                              type="button"
                              className="chatgpt-icon-action"
                              title="Copy message"
                              onClick={() => handleCopyMessage(m.id, m.content)}
                            >
                              {isCopied ? <Check size={13} color="var(--success)" /> : <Copy size={13} />}
                              <span>{isCopied ? "Copied" : "Copy"}</span>
                            </button>
                            <button
                              type="button"
                              className="chatgpt-icon-action"
                              title="Edit message"
                              disabled={sending}
                              onClick={() => handleStartEdit(m)}
                            >
                              <Pencil size={13} />
                              <span>Edit</span>
                            </button>
                          </div>
                        </>
                      )}
                    </div>
                  );
                }

                const hasSources = (meta.researched_sources || []).length > 0;
                const hasMeaningfulHistory = Boolean(
                  meta.relevant_history && !/^no prior/i.test(meta.relevant_history.trim())
                );

                return (
                  <div key={m.id} className="chatgpt-ai-row">
                    <div className="chatgpt-ai-avatar">
                      <Brain size={15} color="#FFFFFF" />
                    </div>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 6 }}>
                        <span style={{ fontSize: "0.77rem", fontWeight: 700, color: "var(--text)" }}>
                          RecallDesk
                        </span>
                        {!m.streaming && meta.issue_category && meta.is_troubleshooting !== false && (
                          <span className="badge badge-neutral" style={{ fontSize: "0.68rem", padding: "1px 7px", textTransform: "capitalize" }}>
                            {String(meta.issue_category).replace(/_/g, " ")}
                          </span>
                        )}
                      </div>

                      {m.content ? (
                        <div className="ai-prose-frame">
                          <MarkdownMessage content={m.content} />
                        </div>
                      ) : (
                        <span style={{ display: "inline-flex", alignItems: "center", gap: 8, color: "var(--text-secondary)" }}>
                          <Loader2 size={14} className="spin" color="var(--accent)" />
                          {streamStatus || "Thinking..."}
                        </span>
                      )}

                      {!m.streaming && m.content && (
                        <div className="chatgpt-msg-actions" style={{ justifyContent: "flex-start", marginTop: 8 }}>
                          <button
                            type="button"
                            className="chatgpt-icon-action"
                            title="Copy response"
                            onClick={() => handleCopyMessage(m.id, m.content)}
                          >
                            {isCopied ? <Check size={13} color="var(--success)" /> : <Copy size={13} />}
                            <span>{isCopied ? "Copied" : "Copy"}</span>
                          </button>
                          {msgIndex === messages.length - 1 && (
                            <button
                              type="button"
                              className="chatgpt-icon-action"
                              title="Regenerate response"
                              disabled={sending}
                              onClick={handleRetryLast}
                            >
                              <RotateCcw size={13} />
                              <span>Retry</span>
                            </button>
                          )}
                        </div>
                      )}

                      {!m.streaming && chips.length > 0 && (
                        <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginTop: 12 }}>
                          {chips.map((reply, rIdx) => (
                            <button
                              key={rIdx}
                              type="button"
                              className="btn btn-secondary btn-sm"
                              style={{ padding: "5px 12px", fontSize: "0.79rem", fontWeight: 500 }}
                              onClick={() => sendText(reply)}
                            >
                              {reply}
                            </button>
                          ))}
                        </div>
                      )}

                      {!m.streaming && isAdmin && showDiagnostics && meta.is_troubleshooting === false && (hasSources || hasMeaningfulHistory) && (
                        <div style={{ marginTop: 10, display: "grid", gap: 6 }}>
                          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                            {hasSources && (
                              <span className="badge badge-accent">
                                {meta.researched_sources.length} Researched Source{meta.researched_sources.length > 1 ? "s" : ""}
                              </span>
                            )}
                            <button
                              type="button"
                              className="btn btn-ghost btn-sm"
                              style={{ padding: "2px 7px", fontSize: "0.74rem" }}
                              onClick={() => setExpandedReasoning((p) => ({ ...p, [m.id]: !reasoningOpen }))}
                            >
                              {reasoningOpen ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                              {reasoningOpen ? "Hide Context" : "Memory & Sources"}
                            </button>
                          </div>
                          {reasoningOpen && (
                            <div className="card" style={{ padding: 11, fontSize: "0.8rem", color: "var(--text-secondary)", display: "grid", gap: 6 }}>
                              {hasMeaningfulHistory && <div><strong>Memory Context:</strong> {meta.relevant_history}</div>}
                              {hasSources && (
                                <div style={{ display: "grid", gap: 4 }}>
                                  <strong>Researched Sources:</strong>
                                  {meta.researched_sources.map((src, sIdx) => (
                                    <div key={sIdx}>
                                      <strong>[{src.source}]</strong>{" "}
                                      {src.url ? (
                                        <a href={src.url} target="_blank" rel="noopener noreferrer" style={{ color: "var(--accent)", textDecoration: "underline" }}>
                                          {src.title}
                                        </a>
                                      ) : (
                                        src.title
                                      )}
                                    </div>
                                  ))}
                                </div>
                              )}
                            </div>
                          )}
                        </div>
                      )}

                      {!m.streaming && meta.is_troubleshooting !== false && (recId || (isAdmin && showDiagnostics)) && (
                        <div className="support-action-card">
                          {isAdmin && showDiagnostics && (
                            <>
                              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 6 }}>
                                <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                                  {meta.issue_continuity === "relapsed_resolved_issue" && (
                                    <span className="badge badge-warning">Relapsed Issue</span>
                                  )}
                                  {meta.returning_issue_detected && meta.issue_continuity !== "relapsed_resolved_issue" && (
                                    <span className="badge badge-accent">Returning Issue Recognized</span>
                                  )}
                                  {meta.frustration_level && meta.frustration_level !== "calm" && (
                                    <span
                                      className={`badge ${
                                        meta.frustration_level === "critical"
                                          ? "badge-error"
                                          : meta.frustration_level === "frustrated"
                                          ? "badge-warning"
                                          : "badge-neutral"
                                      }`}
                                    >
                                      Frustration: {meta.frustration_level}
                                    </span>
                                  )}
                                  {rec && <OutcomeBadge status={recStatus} />}
                                </div>
                                <button
                                  type="button"
                                  className="btn btn-ghost btn-sm"
                                  onClick={() => setExpandedReasoning((p) => ({ ...p, [m.id]: !reasoningOpen }))}
                                >
                                  {reasoningOpen ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                                  {reasoningOpen ? "Hide Context" : "Why This Step"}
                                </button>
                              </div>

                              <div style={{ fontSize: "0.84rem" }}>
                                <strong style={{ color: "var(--accent)" }}>Next Step:</strong> {meta.recommended_action}
                              </div>

                              {blocked.length > 0 && (
                                <div style={{ padding: "7px 10px", borderRadius: 8, background: "var(--error-light)", border: "1px solid var(--error-border)", fontSize: "0.79rem", color: "var(--error)" }}>
                                  <strong>Skipped (previously failed):</strong> {blocked[0]}
                                  {blocked.length > 1 ? ` (+${blocked.length - 1} more)` : ""}
                                </div>
                              )}

                              {meta.escalation_recommended && (
                                <div style={{ padding: "7px 10px", borderRadius: 8, background: "var(--warning-light)", border: "1px solid var(--warning-border)", fontSize: "0.79rem", color: "#925D11" }}>
                                  <strong>Escalation Recommended:</strong> {meta.escalation_reason}
                                </div>
                              )}

                              {reasoningOpen && (
                                <div style={{ padding: 10, borderRadius: 8, background: "var(--surface)", border: "1px solid var(--border)", fontSize: "0.8rem", color: "var(--text-secondary)", display: "grid", gap: 5 }}>
                                  {meta.reason_for_recommendation && <div><strong>AI Reasoning:</strong> {meta.reason_for_recommendation}</div>}
                                  {meta.relevant_history && <div><strong>History Used:</strong> {meta.relevant_history}</div>}
                                  {meta.customer_environment && Object.keys(meta.customer_environment).length > 0 && (
                                    <div>
                                      <strong>Environment:</strong>{" "}
                                      {Object.entries(meta.customer_environment).map(([k, v]) => `${k}: ${v}`).join(" • ")}
                                    </div>
                                  )}
                                  {(meta.frustration_signals || []).length > 0 && (
                                    <div><strong>Frustration Signals:</strong> {meta.frustration_signals.join(", ")}</div>
                                  )}
                                  {meta.resolution_dna?.fingerprint && (
                                    <div>
                                      <strong>Resolution DNA:</strong>{" "}
                                      {meta.resolution_dna.recurrence?.classification} • Confidence{" "}
                                      {Math.round((meta.resolution_dna.next_best_action?.confidence || 0) * 100)}% • Risk{" "}
                                      {meta.resolution_dna.next_best_action?.risk_level || "low"}
                                      {meta.resolution_dna.next_best_action?.requires_confirmation ? " (Confirmation Required)" : ""}
                                    </div>
                                  )}
                                  {meta.execution_diagnostics && (
                                    <div style={{ marginTop: 4, paddingTop: 6, borderTop: "1px dashed var(--border)", display: "grid", gap: 3 }}>
                                      <div><strong>Execution Diagnostics (Admin):</strong> intent={meta.execution_diagnostics.intent_detected} &middot; memory_retrieved={meta.execution_diagnostics.relevant_memories_retrieved_count} &middot; kb_retrieved={meta.execution_diagnostics.knowledge_articles_retrieved_count ?? 0} &middot; search_executed={String(meta.execution_diagnostics.external_search_executed)} &middot; latency={meta.execution_diagnostics.total_processing_time_ms}ms</div>
                                      {(meta.knowledge_sources || []).length > 0 && (
                                        <div><strong>Knowledge Base Used:</strong> {meta.knowledge_sources.map((k) => k.title).join(" • ")}</div>
                                      )}
                                      {meta.execution_diagnostics.context_summary_passed_to_groq?.verified_budget && (
                                        <div><strong>Verified Budget Passed:</strong> {meta.execution_diagnostics.context_summary_passed_to_groq.verified_budget}</div>
                                      )}
                                      {meta.execution_diagnostics.followup_resolved?.resolved_entity && (
                                        <div><strong>Follow-up Resolved:</strong> {meta.execution_diagnostics.followup_resolved.resolved_entity}</div>
                                      )}
                                      {(meta.execution_diagnostics.model_response_generated?.validation_issues || []).length > 0 && (
                                        <div><strong>Validation Guards Triggered:</strong> {meta.execution_diagnostics.model_response_generated.validation_issues.join(", ")}</div>
                                      )}
                                    </div>
                                  )}
                                </div>
                              )}
                            </>
                          )}

                          {!isAdmin && meta.escalation_recommended && activeConvId && (
                            <div style={{ padding: "8px 10px", borderRadius: 8, background: "var(--warning-light)", border: "1px solid var(--warning-border)", fontSize: "0.8rem", display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                              <span>Would you like a human support specialist to step in?</span>
                              <button type="button" className="btn btn-primary btn-sm" disabled={escalating} onClick={handleEscalateToHuman}>
                                <UserCheck size={13} /> Connect Specialist
                              </button>
                            </div>
                          )}

                          {recId && (
                            <div style={{ borderTop: "1px solid var(--border)", paddingTop: 8 }}>
                              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                                <span style={{ fontSize: "0.74rem", fontWeight: 600, color: "var(--text-secondary)" }}>
                                  Did this solve your issue?
                                </span>
                                <button
                                  type="button"
                                  className="btn btn-ghost btn-sm"
                                  style={{ padding: "2px 6px", fontSize: "0.72rem" }}
                                  onClick={() => setShowNoteFor((p) => ({ ...p, [recId]: !noteOpen }))}
                                >
                                  {noteOpen ? "Hide note" : "+ Add note"}
                                </button>
                              </div>
                              {noteOpen && (
                                <input
                                  className="input"
                                  style={{ marginTop: 6, padding: "6px 10px", fontSize: "0.8rem" }}
                                  placeholder="Optional note (e.g., 'Cleared cache, still seeing error')"
                                  value={statementDrafts[recId] || ""}
                                  onChange={(e) => setStatementDrafts((p) => ({ ...p, [recId]: e.target.value }))}
                                />
                              )}
                              <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginTop: 7 }}>
                                {FEEDBACK_OPTIONS.map((opt) => {
                                  const Icon = opt.icon;
                                  return (
                                    <button
                                      key={opt.key}
                                      type="button"
                                      disabled={submittingFb === recId}
                                      className={`btn btn-sm ${recStatus === opt.key ? "btn-primary" : "btn-secondary"}`}
                                      onClick={() => handleFeedback(recId, opt.key)}
                                    >
                                      <Icon size={12} /> {opt.label}
                                    </button>
                                  );
                                })}
                              </div>
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  </div>
                );
              })}
              <div ref={endRef} />
            </div>
          )}
        </div>

        {/* Sticky Centered ChatGPT Pill Composer when conversation has started */}
        {!isEmptyWelcome && (
          <div className="chatgpt-composer-wrap">
            {composerBox}
          </div>
        )}
      </section>

      {/* Optional Right Customer Memory Drawer */}
      {showMemory && (
        <aside className="chatgpt-drawer chatgpt-drawer-right">
          <div style={{ padding: 13, borderBottom: "1px solid var(--border)", display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
            <div style={{ minWidth: 0 }}>
              <strong style={{ fontSize: "0.88rem" }}>What RecallDesk Remembers</strong>
              <div style={{ fontSize: "0.72rem", color: "var(--text-secondary)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                {memoryPanel?.customer_name || user?.full_name}
              </div>
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: 4 }}>
              <button type="button" className="btn btn-ghost btn-sm" onClick={loadMemory} aria-label="Refresh memory">
                <RefreshCw size={14} className={loadingMemory ? "spin" : ""} />
              </button>
              <button
                type="button"
                className="btn btn-ghost btn-sm btn-icon drawer-mobile-close"
                onClick={() => setShowMemory(false)}
                aria-label="Close memory drawer"
              >
                <X size={14} />
              </button>
            </div>
          </div>

          <div className="panel-body-scroll" style={{ display: "grid", gap: 11, alignContent: "start", padding: 12 }}>
            {loadingMemory ? (
              <LoadingSkeleton rows={4} height={64} />
            ) : !memoryPanel ? (
              <EmptyState icon={User} title="No memory loaded" description="Send a message to start building customer memory." />
            ) : (
              <>
                <div style={{ padding: 10, borderRadius: 9, background: "var(--bg)", border: "1px solid var(--border)", display: "grid", gap: 7 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <span style={{ fontSize: "0.72rem", fontWeight: 700, color: "var(--text-secondary)" }}>STATE & ENVIRONMENT</span>
                    <span className={`badge ${mood === "critical" ? "badge-error" : mood === "frustrated" ? "badge-warning" : mood === "mild" ? "badge-accent" : "badge-success"}`}>
                      Mood: {mood}
                    </span>
                  </div>
                  {Object.keys(envObj).length > 0 ? (
                    <div style={{ display: "flex", flexWrap: "wrap", gap: 5 }}>
                      {Object.entries(envObj).map(([k, v]) => (
                        <span key={k} className="badge badge-neutral" style={{ fontSize: "0.72rem" }}>
                          {k}: {v}
                        </span>
                      ))}
                    </div>
                  ) : (
                    <p style={{ fontSize: "0.77rem", color: "var(--text-muted)", margin: 0 }}>
                      Auto-captured when OS, browser, or device is mentioned.
                    </p>
                  )}
                </div>

                <div style={{ padding: 10, borderRadius: 9, background: "var(--error-light)", border: "1px solid var(--error-border)" }}>
                  <div style={{ fontSize: "0.72rem", fontWeight: 700, color: "var(--error)", display: "flex", alignItems: "center", gap: 5 }}>
                    <ShieldAlert size={13} /> FAILED SOLUTIONS ({failedCount})
                  </div>
                  {failedCount > 0 ? (
                    <ul style={{ margin: "6px 0 0", paddingLeft: 16, fontSize: "0.79rem", display: "grid", gap: 4 }}>
                      {memoryPanel.confirmed_failures.slice(0, 5).map((f, i) => (
                        <li key={i}>{f.solution}</li>
                      ))}
                    </ul>
                  ) : (
                    <p style={{ fontSize: "0.78rem", color: "var(--text-secondary)", marginTop: 4 }}>None confirmed.</p>
                  )}
                </div>

                <div style={{ padding: 10, borderRadius: 9, background: "var(--success-light)", border: "1px solid var(--success-border)" }}>
                  <div style={{ fontSize: "0.72rem", fontWeight: 700, color: "var(--success)", display: "flex", alignItems: "center", gap: 5 }}>
                    <CheckCircle2 size={13} /> WORKED BEFORE ({workedCount})
                  </div>
                  {workedCount > 0 ? (
                    <ul style={{ margin: "6px 0 0", paddingLeft: 16, fontSize: "0.79rem", display: "grid", gap: 4 }}>
                      {memoryPanel.confirmed_successes.slice(0, 5).map((s, i) => (
                        <li key={i}>{s.solution}</li>
                      ))}
                    </ul>
                  ) : (
                    <p style={{ fontSize: "0.78rem", color: "var(--text-secondary)", marginTop: 4 }}>None confirmed yet.</p>
                  )}
                </div>

                <div style={{ padding: 10, borderRadius: 9, background: "var(--bg)", border: "1px solid var(--border)" }}>
                  <div style={{ fontSize: "0.72rem", fontWeight: 700, color: "var(--text-secondary)" }}>
                    PREVIOUS TICKETS ({memoryPanel.previous_issues?.length || 0})
                  </div>
                  {memoryPanel.previous_issues?.length ? (
                    <div style={{ display: "grid", gap: 6, marginTop: 6 }}>
                      {memoryPanel.previous_issues.slice(0, 4).map((iss) => (
                        <div key={iss.id} style={{ fontSize: "0.78rem", display: "flex", justifyContent: "space-between", gap: 6 }}>
                          <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{iss.title}</span>
                          <OutcomeBadge status={iss.status} />
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p style={{ fontSize: "0.78rem", color: "var(--text-muted)", marginTop: 4 }}>No prior tickets.</p>
                  )}
                </div>
              </>
            )}
          </div>
        </aside>
      )}
    </div>
  );
}
