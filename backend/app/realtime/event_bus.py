"""Real-time server-confirmed event bus for RecallDesk SSE synchronization."""

from __future__ import annotations

import asyncio
import json
import threading
import uuid
from collections import deque
from dataclasses import dataclass
from typing import Any, AsyncIterator

from app.database.connection import DatabaseManager, utcnow_iso


@dataclass
class Subscriber:
    queue: asyncio.Queue[dict[str, Any]]
    loop: asyncio.AbstractEventLoop
    customer_id: str | None
    is_admin: bool


class RealtimeEventBus:
    """Thread-safe pub/sub bus with event replay for reconnects and customer isolation."""

    def __init__(self, max_buffer: int = 250):
        self._lock = threading.RLock()
        self._subscribers: set[Subscriber] = set()
        self._buffer: deque[dict[str, Any]] = deque(maxlen=max_buffer)

    def publish(
        self,
        *,
        event_type: str,
        customer_id: str | None = None,
        conversation_id: str | None = None,
        data: dict[str, Any] | None = None,
        db: DatabaseManager | None = None,
    ) -> dict[str, Any]:
        event = {
            "id": f"evt_{uuid.uuid4().hex[:14]}",
            "type": event_type,
            "customer_id": customer_id,
            "conversation_id": conversation_id,
            "timestamp": utcnow_iso(),
            "data": data or {},
        }
        if db is not None:
            try:
                db.execute(
                    """
                    INSERT INTO realtime_events_log (id, event_type, customer_id, conversation_id, payload_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event["id"],
                        event_type,
                        customer_id,
                        conversation_id,
                        json.dumps(event["data"]),
                        event["timestamp"],
                    ),
                )
            except Exception:
                pass

        with self._lock:
            self._buffer.append(event)
            subs = list(self._subscribers)

        for sub in subs:
            if not sub.is_admin and sub.customer_id != customer_id:
                continue
            try:
                sub.loop.call_soon_threadsafe(sub.queue.put_nowait, event)
            except Exception:
                pass
        return event

    def get_recent(
        self,
        *,
        customer_id: str | None,
        is_admin: bool,
        after_id: str | None = None,
        limit: int = 40,
    ) -> list[dict[str, Any]]:
        with self._lock:
            events = list(self._buffer)
        if after_id:
            for idx, ev in enumerate(events):
                if ev["id"] == after_id:
                    events = events[idx + 1 :]
                    break
        filtered = [
            ev for ev in events if is_admin or (customer_id and ev.get("customer_id") == customer_id)
        ]
        return filtered[-limit:]

    async def subscribe(
        self,
        *,
        customer_id: str | None,
        is_admin: bool,
        after_id: str | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        loop = asyncio.get_running_loop()
        sub = Subscriber(
            queue=asyncio.Queue(maxsize=200),
            loop=loop,
            customer_id=customer_id,
            is_admin=is_admin,
        )
        with self._lock:
            self._subscribers.add(sub)
        try:
            if after_id:
                for ev in self.get_recent(customer_id=customer_id, is_admin=is_admin, after_id=after_id):
                    yield ev
            while True:
                try:
                    ev = await asyncio.wait_for(sub.queue.get(), timeout=20.0)
                    yield ev
                except asyncio.TimeoutError:
                    yield {"id": "", "type": "heartbeat", "timestamp": utcnow_iso(), "data": {}}
        finally:
            with self._lock:
                self._subscribers.discard(sub)


_shared_bus = RealtimeEventBus()


def get_event_bus() -> RealtimeEventBus:
    return _shared_bus
