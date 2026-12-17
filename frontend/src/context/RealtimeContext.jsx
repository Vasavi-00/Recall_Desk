import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { useAuth } from "./AuthContext";

const RealtimeContext = createContext({
  events: [],
  connectionState: "offline",
  lastSyncAt: null,
  subscribe: () => () => {},
});

export function RealtimeProvider({ children }) {
  const { isAuthenticated, token } = useAuth();
  const [events, setEvents] = useState([]);
  const [connectionState, setConnectionState] = useState("offline");
  const [lastSyncAt, setLastSyncAt] = useState(null);

  const seenIdsRef = useRef(new Set());
  const lastEventIdRef = useRef("");
  const listenersRef = useRef(new Set());

  const pushEvent = useCallback((ev) => {
    if (!ev || ev.type === "heartbeat") return;
    if (ev.id) {
      if (seenIdsRef.current.has(ev.id)) return;
      seenIdsRef.current.add(ev.id);
      if (seenIdsRef.current.size > 400) {
        const first = seenIdsRef.current.values().next().value;
        seenIdsRef.current.delete(first);
      }
      lastEventIdRef.current = ev.id;
    }
    setLastSyncAt(ev.timestamp || new Date().toISOString());
    setEvents((prev) => [ev, ...prev].slice(0, 40));
    for (const cb of listenersRef.current) {
      try {
        cb(ev);
      } catch {
        // ignore listener failure
      }
    }
  }, []);

  const subscribe = useCallback((handler) => {
    listenersRef.current.add(handler);
    return () => {
      listenersRef.current.delete(handler);
    };
  }, []);

  useEffect(() => {
    if (!isAuthenticated || !token) {
      setConnectionState("offline");
      setEvents([]);
      return;
    }
    let active = true;
    let ctrl = null;
    let reconnectTimer = null;

    api
      .getRecentEvents("", 25)
      .then((res) => {
        if (!active) return;
        for (const ev of res.items || []) {
          pushEvent(ev);
        }
      })
      .catch(() => {});

    const connect = () => {
      if (!active) return;
      ctrl = new AbortController();
      setConnectionState("connecting");
      api
        .streamRealtimeEvents({
          afterId: lastEventIdRef.current,
          signal: ctrl.signal,
          onOpen: () => active && setConnectionState("connected"),
          onEvent: (ev) => active && pushEvent(ev),
        })
        .catch(() => {})
        .finally(() => {
          if (!active) return;
          setConnectionState("reconnecting");
          reconnectTimer = window.setTimeout(connect, 3500);
        });
    };
    connect();

    return () => {
      active = false;
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
      if (ctrl) ctrl.abort();
    };
  }, [isAuthenticated, token, pushEvent]);

  return (
    <RealtimeContext.Provider value={{ events, connectionState, lastSyncAt, subscribe }}>
      {children}
    </RealtimeContext.Provider>
  );
}

export function useRealtime() {
  return useContext(RealtimeContext);
}
