"""Lenses: per-application interpreters of focus history. See base.py for the contract.

Also home to the two questions the rest of Iris asks about activity:
  report(...)  what did I do in this app, in this range?
  blocks(...)  where are the breaks? (a block = activity without a break of 45+ min)
"""

from __future__ import annotations

import importlib
import inspect
import logging
import pkgutil
import time
from typing import TYPE_CHECKING, Any

from .base import Generic, Lens

if TYPE_CHECKING:
    from iris.core.runtime import Context

log = logging.getLogger("iris.lenses")
BREAK = 45 * 60


class Lenses:
    def __init__(self, ctx: "Context"):
        self.ctx = ctx
        self.all: list[Lens] = []
        for mod in pkgutil.iter_modules(__path__):
            if mod.name.startswith("_") or mod.name == "base":
                continue
            try:
                module = importlib.import_module(f"{__name__}.{mod.name}")
            except Exception as exc:
                log.warning("lens module %s failed to import: %s", mod.name, exc)
                continue
            for _, cls in inspect.getmembers(module, inspect.isclass):
                if issubclass(cls, Lens) and cls.__module__ == module.__name__ and cls.id and not inspect.isabstract(cls):
                    try:
                        lens = cls(ctx)
                        if lens.available():
                            self.all.append(lens)
                    except Exception as exc:
                        log.warning("lens %s failed: %s", cls.id, exc)
        self.all.append(Generic(ctx))
        self.all.sort(key=lambda l: l.priority)
        log.info("lenses: %s", ", ".join(l.id for l in self.all))

    def find(self, key: str | None, label: str | None) -> Lens:
        for lens in self.all:
            if lens.matches(key, label):
                return lens
        return self.all[-1]

    # ---- reports -------------------------------------------------------
    def report(self, label: str, key: str | None, start: float, end: float) -> dict[str, Any]:
        store = self.ctx.store
        raw = [s for s in store.sessions(start, end, app=label) if not s["afk"]]
        if key is None:
            key = next((s["exe"] for s in reversed(raw) if s.get("exe")), None)
        rows = []
        for s in raw:
            a, b = max(s["start"], start), min(s["end"], end)
            if b > a:
                rows.append({"title": s["title"] or "", "start": a, "end": b, "seconds": b - a})
        lens = self.find(key, label)
        t0 = time.perf_counter()
        out = lens.build(rows, start, end, label)
        spans = _merge([(r["start"], r["end"]) for r in rows])
        out.update({
            "app": label, "key": key, "lens": lens.id,
            "total": round(out.get("total", sum(r["seconds"] for r in rows))),
            "first": rows[0]["start"] if rows else None,
            "last": rows[-1]["end"] if rows else None,
            "spans": out.get("spans", spans),
            "range": {"start": start, "end": end},
        })
        out["resume"] = lens.resume(out, start, end)
        launcher = lens.launcher()
        out["launch"] = launcher
        log.debug("report %s via %s in %.0f ms", label, lens.id, (time.perf_counter() - t0) * 1000)
        return out

    def launchers(self) -> list[tuple[Lens, dict]]:
        out = []
        for lens in self.all:
            try:
                spec = lens.launcher()
            except Exception:
                spec = None
            if spec:
                out.append((lens, spec))
        return out


def _merge(spans: list[tuple[float, float]], join: float = 5) -> list[list[float]]:
    out: list[list[float]] = []
    for a, b in sorted(spans):
        if out and a - out[-1][1] <= join:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def blocks(store, start: float, end: float, gap: float = BREAK) -> list[dict[str, Any]]:
    """Stretches of activity separated by breaks (away, asleep, off) of `gap` or more."""
    out: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for s in store.sessions(start, end):
        if s["afk"]:
            continue
        a, b = max(s["start"], start), min(s["end"], end)
        if b <= a:
            continue
        if cur is None or a - cur["end"] > gap:
            cur = {"start": a, "end": b, "active": 0.0, "apps": {}}
            out.append(cur)
        cur["end"] = max(cur["end"], b)
        cur["active"] += b - a
        app = cur["apps"].setdefault(s["app"], {"app": s["app"], "key": s.get("exe"), "seconds": 0.0})
        app["seconds"] += b - a
        if s.get("exe"):
            app["key"] = s["exe"]
    for blk in out:
        blk["apps"] = sorted(blk["apps"].values(), key=lambda x: x["seconds"], reverse=True)
        blk["active"] = round(blk["active"])
    return out
