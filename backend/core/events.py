"""Real-time SSE event bus with SQLite persistence for live pipeline progress."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Any, AsyncIterator


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class EventBus:
    """Thread-safe broadcaster delivering live pipeline events to SSE subscribers."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: set[tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]] = set()

    def publish(
        self,
        event_type: str,
        payload: dict[str, Any],
        *,
        run_id: int | None = None,
        conn: sqlite3.Connection | None = None,
    ) -> dict[str, Any]:
        """Broadcast an event to live subscribers and optionally persist to run_events."""
        evt = {
            "type": event_type,
            "run_id": run_id,
            "timestamp": utc_now_iso(),
            "data": payload,
        }
        if conn is not None and run_id is not None:
            try:
                with conn:
                    conn.execute(
                        "INSERT INTO run_events (run_id, event_type, payload_json, created_at) VALUES (?, ?, ?, ?)",
                        (int(run_id), event_type, json.dumps(payload, ensure_ascii=False), evt["timestamp"]),
                    )
            except Exception:
                pass

        with self._lock:
            subs = list(self._subscribers)
        for loop, queue in subs:
            if not loop.is_closed():
                loop.call_soon_threadsafe(self._safe_put, queue, evt)
        return evt

    @staticmethod
    def _safe_put(queue: asyncio.Queue[dict[str, Any]], item: dict[str, Any]) -> None:
        try:
            queue.put_nowait(item)
        except asyncio.QueueFull:
            try:
                queue.get_nowait()
                queue.put_nowait(item)
            except Exception:
                pass

    async def subscribe(self) -> AsyncIterator[dict[str, Any]]:
        """Yield live events for an SSE connection until disconnect."""
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=200)
        entry = (loop, queue)
        with self._lock:
            self._subscribers.add(entry)
        try:
            while True:
                try:
                    evt = await asyncio.wait_for(queue.get(), timeout=20.0)
                    yield evt
                except asyncio.TimeoutError:
                    yield {"type": "heartbeat", "timestamp": utc_now_iso(), "data": {}}
        finally:
            with self._lock:
                self._subscribers.discard(entry)


event_bus = EventBus()
