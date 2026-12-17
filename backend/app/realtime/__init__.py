"""Real-time event infrastructure for RecallDesk."""

from app.realtime.event_bus import RealtimeEventBus, get_event_bus

__all__ = ["RealtimeEventBus", "get_event_bus"]
