/**
 * Centralized API client for RecallDesk FastAPI backend.
 * Reads optional VITE_API_BASE_URL; defaults to relative "/api" (proxied in dev).
 */

const DEFAULT_PROD_API_BASE = import.meta.env?.PROD ? "https://recall-desk-e1mo.onrender.com" : "";
const API_BASE = (import.meta.env?.VITE_API_BASE_URL || DEFAULT_PROD_API_BASE).replace(/\/$/, "");

let authTokenGetter = () => localStorage.getItem("recalldesk_token");
let unauthorizedHandler = () => {};

export function configureApiAuth({ getToken, onUnauthorized }) {
  if (getToken) authTokenGetter = getToken;
  if (onUnauthorized) unauthorizedHandler = onUnauthorized;
}

function isHtmlResponse(response, text) {
  const contentType = (response.headers?.get?.("content-type") || "").toLowerCase();
  const trimmed = (text || "").trimStart().toLowerCase();
  return contentType.includes("text/html") || trimmed.startsWith("<!doctype") || trimmed.startsWith("<html");
}

function backendConnectionMessage() {
  return API_BASE
    ? `Unable to reach backend API at ${API_BASE}. Check that the Render backend is live and CORS_ORIGINS includes this site.`
    : "Backend API is not connected. Deploy the FastAPI backend on Render and set VITE_API_BASE_URL in Vercel Environment Variables.";
}

async function request(path, { method = "GET", body, auth = true } = {}) {
  const headers = {
    "Content-Type": "application/json",
  };
  if (auth) {
    const token = authTokenGetter();
    if (token) {
      headers.Authorization = `Bearer ${token}`;
    }
  }

  const response = await fetch(`${API_BASE}${path}`, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });

  const text = await response.text();
  if (isHtmlResponse(response, text) || (!API_BASE && (response.status === 404 || response.status === 405))) {
    const err = new Error(backendConnectionMessage());
    err.status = response.status;
    throw err;
  }

  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { detail: text };
  }

  if (!response.ok) {
    if (response.status === 401 && auth) {
      unauthorizedHandler();
    }
    const detail =
      (data && (data.detail || data.message)) ||
      `Request failed with status ${response.status}`;
    const err = new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    err.status = response.status;
    err.payload = data;
    throw err;
  }
  return data;
}

export const api = {
  health: () => request("/api/health", { auth: false }),
  register: (payload) => request("/api/auth/register", { method: "POST", body: payload, auth: false }),
  login: (payload) => request("/api/auth/login", { method: "POST", body: payload, auth: false }),
  updateAccount: (payload) => request("/api/auth/account", { method: "PATCH", body: payload }),
  changePassword: (payload) => request("/api/auth/change-password", { method: "POST", body: payload }),

  sendChatMessage: (payload) => request("/api/chat/message", { method: "POST", body: payload }),
  streamChatMessage: async (payload, { onStatus, onDelta, onReplace, onDone, signal } = {}) => {
    const headers = { "Content-Type": "application/json" };
    const token = authTokenGetter();
    if (token) headers.Authorization = `Bearer ${token}`;

    const response = await fetch(`${API_BASE}/api/chat/message/stream`, {
      method: "POST",
      headers,
      body: JSON.stringify(payload),
      signal,
    });

    const streamContentType = (response.headers?.get?.("content-type") || "").toLowerCase();
    if (streamContentType.includes("text/html") || (!API_BASE && (response.status === 404 || response.status === 405))) {
      throw new Error(backendConnectionMessage());
    }

    if (!response.ok || !response.body) {
      if (response.status === 401) unauthorizedHandler();
      const errText = await response.text().catch(() => "");
      let detail = `Request failed with status ${response.status}`;
      try {
        const parsed = errText ? JSON.parse(errText) : null;
        if (parsed?.detail) detail = parsed.detail;
      } catch {
        if (errText) detail = errText;
      }
      throw new Error(detail);
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let finalResponse = null;

    const processFrame = (frame) => {
      for (const rawLine of frame.split("\n")) {
        if (!rawLine.startsWith("data:")) continue;
        const jsonStr = rawLine.slice(5).trim();
        if (!jsonStr) continue;
        const ev = JSON.parse(jsonStr);
        if (ev.type === "status" && onStatus) onStatus(ev);
        else if (ev.type === "delta" && onDelta) onDelta(ev.text || "");
        else if (ev.type === "replace" && onReplace) onReplace(ev.text || "");
        else if (ev.type === "done") {
          finalResponse = ev.response;
          if (onDone) onDone(ev.response);
        } else if (ev.type === "error") {
          throw new Error(ev.detail || "Streaming error");
        }
      }
    };

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const frames = buffer.split("\n\n");
      buffer = frames.pop() || "";
      for (const frame of frames) {
        processFrame(frame);
      }
    }
    if (buffer.trim()) {
      processFrame(buffer);
    }

    if (!finalResponse) {
      throw new Error("Stream ended without a final response");
    }
    return finalResponse;
  },
  submitFeedback: (payload) => request("/api/chat/feedback", { method: "POST", body: payload }),

  listConversations: ({ q = "", issueCategory = "all", status = "all", customerId = "", startDate = "", endDate = "", limit = 30, offset = 0 } = {}) => {
    const params = new URLSearchParams();
    if (q) params.set("q", q);
    if (issueCategory && issueCategory !== "all") params.set("issue_category", issueCategory);
    if (status && status !== "all") params.set("status", status);
    if (customerId) params.set("customer_id", customerId);
    if (startDate) params.set("start_date", startDate);
    if (endDate) params.set("end_date", endDate);
    params.set("limit", String(limit));
    params.set("offset", String(offset));
    return request(`/api/conversations?${params.toString()}`);
  },
  getConversation: (conversationId) => request(`/api/conversations/${encodeURIComponent(conversationId)}`),

  listCustomers: ({ q = "", status = "active", limit = 50, offset = 0 } = {}) => {
    const params = new URLSearchParams();
    if (q) params.set("q", q);
    if (status) params.set("status", status);
    params.set("limit", String(limit));
    params.set("offset", String(offset));
    return request(`/api/customers?${params.toString()}`);
  },
  createCustomer: (payload) => request("/api/customers", { method: "POST", body: payload }),
  getCustomer: (customerId) => request(`/api/customers/${encodeURIComponent(customerId)}`),
  updateCustomer: (customerId, payload) => request(`/api/customers/${encodeURIComponent(customerId)}`, { method: "PATCH", body: payload }),
  archiveCustomer: (customerId, archived = true) =>
    request(`/api/customers/${encodeURIComponent(customerId)}/archive`, { method: "POST", body: { archived } }),
  getCustomerMemory: (customerId, reflect = false) =>
    request(`/api/customers/${encodeURIComponent(customerId)}/memory?reflect=${reflect ? "true" : "false"}`),

  getMyResolutionDna: (reflect = false) =>
    request(`/api/resolution-dna/me?reflect=${reflect ? "true" : "false"}`),
  getCustomerResolutionDna: (customerId, reflect = false) =>
    request(`/api/resolution-dna/customers/${encodeURIComponent(customerId)}?reflect=${reflect ? "true" : "false"}`),
  getResolutionDnaMetrics: () => request("/api/resolution-dna/metrics"),

  getMyProfile: () => request("/api/customers/me"),
  getMyMemory: (reflect = false) => request(`/api/customers/me/memory?reflect=${reflect ? "true" : "false"}`),
  updateMyPreferences: (payload) => request("/api/customers/me/preferences", { method: "PATCH", body: payload }),
  deleteMyData: () => request("/api/customers/me/data", { method: "DELETE" }),

  getWorkspaceOverview: (days = 30) => request(`/api/analytics/workspace-overview?days=${days}`),
  getAnalyticsOverview: ({ days = null, startDate = "", endDate = "" } = {}) => {
    const params = new URLSearchParams();
    if (days) params.set("days", String(days));
    if (startDate) params.set("start_date", startDate);
    if (endDate) params.set("end_date", endDate);
    const qs = params.toString();
    return request(`/api/analytics/overview${qs ? `?${qs}` : ""}`);
  },
  getAnalyticsIssues: ({ days = null, startDate = "", endDate = "" } = {}) => {
    const params = new URLSearchParams();
    if (days) params.set("days", String(days));
    if (startDate) params.set("start_date", startDate);
    if (endDate) params.set("end_date", endDate);
    const qs = params.toString();
    return request(`/api/analytics/issues${qs ? `?${qs}` : ""}`);
  },
  getIntelligenceOverview: () => request("/api/intelligence/overview"),

  getSettings: () => request("/api/settings"),
  updateSettings: (payload) => request("/api/settings", { method: "PATCH", body: payload }),

  getRecentEvents: (afterId = "", limit = 30) =>
    request(`/api/events/recent?limit=${limit}${afterId ? `&after_id=${encodeURIComponent(afterId)}` : ""}`),
  streamRealtimeEvents: async ({ afterId = "", onEvent, onOpen, onError, signal } = {}) => {
    const token = authTokenGetter();
    const headers = token ? { Authorization: `Bearer ${token}` } : {};
    const url = `${API_BASE}/api/events/stream${afterId ? `?after_id=${encodeURIComponent(afterId)}` : ""}`;
    const response = await fetch(url, { method: "GET", headers, signal });
    const streamContentType = (response.headers?.get?.("content-type") || "").toLowerCase();
    if (streamContentType.includes("text/html") || (!API_BASE && (response.status === 404 || response.status === 405))) {
      throw new Error(backendConnectionMessage());
    }

    if (!response.ok || !response.body) {
      if (response.status === 401) unauthorizedHandler();
      throw new Error(`SSE connection failed (${response.status})`);
    }
    if (onOpen) onOpen();
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const frames = buffer.split("\n\n");
      buffer = frames.pop() || "";
      for (const frame of frames) {
        for (const line of frame.split("\n")) {
          if (!line.startsWith("data:")) continue;
          const raw = line.slice(5).trim();
          if (!raw) continue;
          try {
            const ev = JSON.parse(raw);
            if (onEvent) onEvent(ev);
          } catch {
            // ignore partial frame
          }
        }
      }
    }
    if (onError) onError(new Error("SSE disconnected"));
  },

  getMyTwin: () => request("/api/twin/me"),
  getCustomerTwin: (customerId) => request(`/api/twin/customers/${encodeURIComponent(customerId)}`),
  correctTwinFact: (customerId, payload) =>
    request(`/api/twin/customers/${encodeURIComponent(customerId)}/facts`, { method: "PATCH", body: payload }),

  listPromises: ({ customerId = "", status = "ALL" } = {}) => {
    const params = new URLSearchParams();
    if (customerId) params.set("customer_id", customerId);
    if (status && status !== "ALL") params.set("status", status);
    const qs = params.toString();
    return request(`/api/promises${qs ? `?${qs}` : ""}`);
  },
  createPromise: (payload) => request("/api/promises", { method: "POST", body: payload }),
  updatePromise: (promiseId, payload) =>
    request(`/api/promises/${encodeURIComponent(promiseId)}`, { method: "PATCH", body: payload }),

  listEscalations: (customerId = "") =>
    request(`/api/escalations${customerId ? `?customer_id=${encodeURIComponent(customerId)}` : ""}`),
  createEscalation: (payload) => request("/api/escalations", { method: "POST", body: payload }),
  updateEscalation: (escalationId, payload) =>
    request(`/api/escalations/${encodeURIComponent(escalationId)}`, { method: "PATCH", body: payload }),

  getMyReplay: (issueId = "") =>
    request(`/api/replay/me${issueId ? `?issue_id=${encodeURIComponent(issueId)}` : ""}`),
  getCustomerReplay: (customerId, issueId = "") =>
    request(`/api/replay/customers/${encodeURIComponent(customerId)}${issueId ? `?issue_id=${encodeURIComponent(issueId)}` : ""}`),

  simulateActions: ({ customerId = "", issueText = "" } = {}) => {
    const params = new URLSearchParams();
    if (customerId) params.set("customer_id", customerId);
    if (issueText) params.set("issue_text", issueText);
    const qs = params.toString();
    return request(`/api/simulator/evaluate${qs ? `?${qs}` : ""}`);
  },

  getCollectiveIntelligence: () => request("/api/collective-intelligence"),
  getProactiveRadar: () => request("/api/radar"),

  listKnowledge: ({ q = "", category = "all" } = {}) => {
    const params = new URLSearchParams();
    if (q) params.set("q", q);
    if (category && category !== "all") params.set("category", category);
    const qs = params.toString();
    return request(`/api/knowledge${qs ? `?${qs}` : ""}`);
  },
  createKnowledge: (payload) => request("/api/knowledge", { method: "POST", body: payload }),
};
