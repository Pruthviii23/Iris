"""In-memory live state: latest samples, short ring buffers, subscribers.

Everything the dashboard sees in real time flows through here. All methods
are called from the event loop thread, so no locking is needed.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from typing import Any

from .plugin import Sample


class Ring:
    """Fixed-length (t, v) series for one metric."""

    __slots__ = ("t", "v")

    def __init__(self, maxlen: int):
        self.t: deque[float] = deque(maxlen=maxlen)
        self.v: deque[float] = deque(maxlen=maxlen)

    def push(self, t: float, v: float) -> None:
        self.t.append(t)
        self.v.append(v)

    def since(self, t0: float) -> tuple[list[float], list[float]]:
        ts, vs = list(self.t), list(self.v)
        i = 0
        while i < len(ts) and ts[i] < t0:
            i += 1
        return ts[i:], vs[i:]

    def last(self) -> float | None:
        return self.v[-1] if self.v else None


class Bus:
    def __init__(self, ring_seconds: int = 900):
        self.ring_seconds = ring_seconds
        self.rings: dict[str, Ring] = {}
        self.latest: dict[str, dict[str, Any]] = {}
        self._subs: set[asyncio.Queue] = set()

    # ---- samples -------------------------------------------------------
    def publish(self, collector_id: str, interval: float, sample: Sample) -> None:
        t = time.time()
        maxlen = max(16, int(self.ring_seconds / max(interval, 0.25)))
        for key, val in sample.metrics.items():
            if val is None:
                continue
            ring = self.rings.get(key)
            if ring is None:
                ring = self.rings[key] = Ring(maxlen)
            ring.push(t, float(val))
        msg = {"type": "sample", "c": collector_id, "t": t, "m": sample.metrics, "d": sample.detail}
        self.latest[collector_id] = msg
        self._broadcast(msg)

    def value(self, key: str) -> float | None:
        ring = self.rings.get(key)
        return ring.last() if ring else None

    def window(self, key: str, seconds: float) -> list[float]:
        ring = self.rings.get(key)
        if not ring:
            return []
        return ring.since(time.time() - seconds)[1]

    def snapshot(self, seconds: float = 300) -> dict[str, list[list[float]]]:
        """Recent series for every metric, for a freshly connected client."""
        t0 = time.time() - seconds
        out = {}
        for key, ring in self.rings.items():
            ts, vs = ring.since(t0)
            out[key] = [[round(t, 2) for t in ts], vs]
        return out

    # ---- push messages (events, insights, suggestions) -----------------
    def push(self, msg: dict[str, Any]) -> None:
        self._broadcast(msg)

    # ---- subscribers ---------------------------------------------------
    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=512)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)

    def _broadcast(self, msg: dict[str, Any]) -> None:
        for q in list(self._subs):
            try:
                q.put_nowait(msg)
            except asyncio.QueueFull:
                # A stalled tab must never back-pressure the collectors.
                try:
                    q.get_nowait()
                    q.put_nowait(msg)
                except Exception:
                    pass
