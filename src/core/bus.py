from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Callable, Coroutine

logger = logging.getLogger(__name__)

SubscriberCallback = Callable[[dict[str, Any]], Coroutine[Any, Any, None]]


class EventBus:
    """In-process async pub/sub bus connecting ingestion, sub-agents, and WebSockets."""

    def __init__(self, max_queue_size: int = 512):
        self._max_queue_size = max_queue_size
        self._queues: set[asyncio.Queue[dict[str, Any]]] = set()
        self._handlers: dict[str, list[SubscriberCallback]] = {}

    def on(self, event_type: str, callback: SubscriberCallback) -> None:
        self._handlers.setdefault(event_type, []).append(callback)

    def subscribe_queue(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=self._max_queue_size)
        self._queues.add(q)
        return q

    def unsubscribe_queue(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        self._queues.discard(q)

    async def publish(self, event_type: str, payload: dict[str, Any]) -> None:
        envelope = {
            "type": event_type,
            "ts": datetime.now(timezone.utc).isoformat(),
            "data": payload,
        }

        for q in list(self._queues):
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait(envelope)
            except asyncio.QueueFull:
                pass

        callbacks = list(self._handlers.get(event_type, [])) + list(self._handlers.get("*", []))
        for cb in callbacks:
            try:
                await cb(envelope)
            except Exception:
                logger.exception("Error in event bus handler for %s", event_type)


_BUS: EventBus | None = None


def get_event_bus() -> EventBus:
    global _BUS
    if _BUS is None:
        _BUS = EventBus()
    return _BUS
