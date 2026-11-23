from __future__ import annotations

import threading
from collections import deque
from typing import Any

from app.config import settings


class TraceStore:
    """Thread-safe in-memory audit trace store (never writes to football.db)."""

    def __init__(self, maxlen: int = settings.max_trace_history) -> None:
        self._lock = threading.Lock()
        self._traces: deque[dict[str, Any]] = deque(maxlen=maxlen)
        self._by_id: dict[str, dict[str, Any]] = {}

    def add(self, trace: dict[str, Any]) -> None:
        with self._lock:
            if len(self._traces) == self._traces.maxlen:
                oldest = self._traces.popleft()
                self._by_id.pop(oldest["trace_id"], None)
            self._traces.append(trace)
            self._by_id[trace["trace_id"]] = trace

    def list_recent(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock:
            items = list(self._traces)
        items.reverse()
        return items[:limit]

    def get(self, trace_id: str) -> dict[str, Any] | None:
        with self._lock:
            return self._by_id.get(trace_id)

    def set_feedback(self, trace_id: str, rating: str, note: str | None = None) -> bool:
        with self._lock:
            item = self._by_id.get(trace_id)
            if not item:
                return False
            item["feedback"] = {"rating": rating, "note": note}
            return True

    def stats(self) -> dict[str, Any]:
        with self._lock:
            items = list(self._traces)
        by_cap: dict[str, int] = {}
        fb_up = 0
        fb_down = 0
        for it in items:
            cap = it.get("capability", "unknown")
            by_cap[cap] = by_cap.get(cap, 0) + 1
            fb = it.get("feedback")
            if isinstance(fb, dict):
                if fb.get("rating") == "up":
                    fb_up += 1
                elif fb.get("rating") == "down":
                    fb_down += 1
        return {
            "total_traces": len(items),
            "by_capability": by_cap,
            "feedback_up": fb_up,
            "feedback_down": fb_down,
        }


trace_store = TraceStore()