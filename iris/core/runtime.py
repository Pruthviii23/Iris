"""The runner: owns the context and drives every plugin on its own cadence."""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from typing import Any

from . import registry
from .bus import Bus
from .plugin import Analyzer, Collector
from .store import Store

log = logging.getLogger("iris.runtime")


class PluginStatus:
    __slots__ = ("id", "kind", "interval", "description", "runs", "errors", "last_ms", "avg_ms", "last_error", "last_run")

    def __init__(self, pid: str, kind: str, interval: float, description: str):
        self.id, self.kind, self.interval, self.description = pid, kind, interval, description
        self.runs = self.errors = 0
        self.last_ms = self.avg_ms = 0.0
        self.last_error: str | None = None
        self.last_run: float | None = None

    def record(self, ms: float, error: str | None = None) -> None:
        self.runs += 1
        self.last_ms = ms
        self.avg_ms = ms if self.runs == 1 else self.avg_ms * 0.9 + ms * 0.1
        self.last_run = time.time()
        if error:
            self.errors += 1
            self.last_error = error

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "kind": self.kind, "interval": self.interval, "description": self.description,
            "runs": self.runs, "errors": self.errors, "last_ms": round(self.last_ms, 2),
            "avg_ms": round(self.avg_ms, 2), "last_error": self.last_error, "last_run": self.last_run,
        }


class Context:
    """Everything a plugin may touch. Passed to every collector and analyzer."""

    def __init__(self, cfg: dict[str, Any]):
        self.cfg = cfg
        self.started = time.time()
        self.bus = Bus(cfg["live"]["ring_seconds"])
        s = cfg["storage"]
        self.store = Store(Path(s["path"]), s["bucket_seconds"], s["retention_days"])
        self.collectors: dict[str, Collector] = {}
        self.analyzers: dict[str, Analyzer] = {}
        self.status: dict[str, PluginStatus] = {}
        self.suggestions: dict[str, dict[str, Any]] = {}
        self.llm = None  # set in __main__ when enabled
        self._event_marks: dict[str, float] = {}

        from .actions import Actions
        from .icons import IconCache

        self.actions = Actions()
        self.icons = IconCache(Path(s["path"]).parent / "cache" / "icons")
        self.lenses = None  # set in Runtime.load_plugins (lenses import plugins lazily)
        self.productivity = None  # set in Runtime.load_plugins, after the lenses it relies on
        self.productivity_summary = None  # today's summary, refreshed by analyzers/productivity.py

    # ---- signals -------------------------------------------------------
    def emit(self, kind: str, severity: str, title: str, body: str | None = None,
             data: Any = None, key: str | None = None, cooldown: float = 600) -> dict | None:
        """Raise a signal. `key` + `cooldown` stop the same thing repeating."""
        now = time.time()
        if key:
            last = self._event_marks.get(key)
            if last and now - last < cooldown:
                return None
            self._event_marks[key] = now
        ev = {"ts": now, "kind": kind, "severity": severity, "title": title, "body": body, "data": data}
        ev["id"] = self.store.add_event(ev)
        self.bus.push({"type": "event", "event": ev})
        log.info("[%s] %s", severity, title)
        return ev

    def set_suggestions(self, source: str, items: list[dict[str, Any]]) -> None:
        for sid in [k for k, v in self.suggestions.items() if v.get("source") == source]:
            del self.suggestions[sid]
        for it in items:
            it["source"] = source
            self.suggestions[it["id"]] = it
        self.bus.push({"type": "suggestions", "items": list(self.suggestions.values())})

    def collector_info(self) -> dict[str, Any]:
        return {cid: c.info() for cid, c in self.collectors.items()}


class Runtime:
    def __init__(self, ctx: Context):
        self.ctx = ctx
        self._tasks: list[asyncio.Task] = []

    def load_plugins(self) -> None:
        from iris.lenses import Lenses

        self.ctx.lenses = Lenses(self.ctx)
        from iris.productivity import Productivity

        self.ctx.productivity = Productivity(self.ctx)
        cfg = self.ctx.cfg
        for kind, classes, target in (
            ("collectors", registry.collectors(), self.ctx.collectors),
            ("analyzers", registry.analyzers(), self.ctx.analyzers),
        ):
            for cls in classes:
                opts = dict(cfg[kind].get(cls.id, {}))
                if opts.pop("enabled", True) is False:
                    log.info("%s %s disabled in config", kind[:-1], cls.id)
                    continue
                try:
                    plugin = cls(self.ctx, opts)
                    if "interval" in opts:
                        plugin.interval = float(opts["interval"])
                    if not plugin.available():
                        log.info("%s %s not available here", kind[:-1], cls.id)
                        continue
                except Exception as exc:
                    log.warning("%s %s failed to load: %s", kind[:-1], cls.id, exc)
                    continue
                target[cls.id] = plugin
                self.ctx.status[cls.id] = PluginStatus(cls.id, kind[:-1], plugin.interval, cls.description)
        log.info("collectors: %s", ", ".join(self.ctx.collectors))
        log.info("analyzers: %s", ", ".join(self.ctx.analyzers))

    async def start(self) -> None:
        for c in self.ctx.collectors.values():
            self._tasks.append(asyncio.create_task(self._run_collector(c), name=f"c:{c.id}"))
        for a in self.ctx.analyzers.values():
            self._tasks.append(asyncio.create_task(self._run_analyzer(a), name=f"a:{a.id}"))
        self._tasks.append(asyncio.create_task(self._housekeeping(), name="housekeeping"))

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self.ctx.store.close()

    async def _run_collector(self, c: Collector) -> None:
        st = self.ctx.status[c.id]
        try:
            await asyncio.to_thread(c.setup)
        except Exception as exc:
            st.record(0, f"setup: {exc}")
            log.exception("collector %s setup failed", c.id)
            return
        next_at = time.monotonic()
        while True:
            t0 = time.perf_counter()
            try:
                sample = await asyncio.to_thread(c.sample)
                self.ctx.bus.publish(c.id, c.interval, sample)
                if c.persist and sample.metrics:
                    self.ctx.store.accumulate(sample.metrics)
                st.record((time.perf_counter() - t0) * 1000)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                st.record((time.perf_counter() - t0) * 1000, str(exc))
                if st.errors in (1, 10, 100):
                    log.exception("collector %s failed", c.id)
            next_at += c.interval
            delay = next_at - time.monotonic()
            if delay < 0:  # fell behind (sleep/hibernate): realign instead of bursting
                next_at = time.monotonic()
                delay = c.interval
            await asyncio.sleep(delay)

    async def _run_analyzer(self, a: Analyzer) -> None:
        st = self.ctx.status[a.id]
        try:
            await a.start()
        except Exception as exc:
            st.record(0, f"start: {exc}")
            log.exception("analyzer %s start failed", a.id)
            return
        while True:
            t0 = time.perf_counter()
            try:
                await a.run()
                st.record((time.perf_counter() - t0) * 1000)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                st.record((time.perf_counter() - t0) * 1000, str(exc))
                log.exception("analyzer %s failed", a.id)
            await asyncio.sleep(a.interval)

    async def _housekeeping(self) -> None:
        while True:
            await asyncio.sleep(3600)
            try:
                await asyncio.to_thread(self.ctx.store.prune)
            except Exception:
                log.exception("prune failed")
