"""Keeps the model's notes fresh, without keeping the model busy.

Every `interval` (default 5 minutes) this looks at what changed and rewrites only
the notes whose activity moved on: 3+ minutes of new activity since the note was
written (see notes.is_stale). In priority order:

  1. the recap of the session you're in (Resume, "This session")
  2. today's productivity review
  3. notes for the apps you used since the last pass, busiest first
  4. the brief (hourly by itself; refreshed here when activity moved on)

At most `max_per_pass` notes are written per pass (default 3); the rest wait for
the next one. A pass is skipped entirely when you're away (nothing changed),
when the model is busy, or when the PC is working hard (a game, a render), so the
model never competes with you for the GPU. Apps you didn't touch recently get
their note refreshed when you open them instead.

    [analyzers.autonotes]
    interval = 300          # 600 = every 10 minutes
    max_per_pass = 3
    stale_after = 180       # seconds of new activity before a note is out of date
    busy_gpu = 50           # skip the pass when GPU load (last minute avg) is above this %
    busy_cpu = 60           # ...or CPU load is above this %
"""

from __future__ import annotations

import asyncio
import logging
import time

from iris import notes
from iris.core.plugin import Analyzer
from iris.productivity import note_kind

log = logging.getLogger("iris.analyzers.autonotes")


class AutoNotes(Analyzer):
    id = "autonotes"
    interval = 300.0
    description = "Rewrites the model's notes when your activity has moved on"

    def available(self) -> bool:
        return self.ctx.llm is not None

    async def start(self) -> None:
        self._last = time.time()
        await asyncio.sleep(float(self.options.get("first_run_delay", 150)))

    # ---- guards ---------------------------------------------------------
    def _avg(self, key: str, seconds: float = 60) -> float | None:
        vals = [v for v in self.ctx.bus.window(key, seconds) if v is not None]
        return sum(vals) / len(vals) if vals else self.ctx.bus.value(key)

    def _busy_reason(self) -> str | None:
        llm = self.ctx.llm
        if llm.busy:
            return "model busy"
        act = self.ctx.bus.latest.get("activity")
        if act and (act.get("d") or {}).get("afk"):
            return "you're away"
        gpu, cpu = self._avg("gpu.util"), self._avg("cpu.total")
        if gpu is not None and gpu > float(self.options.get("busy_gpu", 50)):
            return f"GPU busy ({gpu:.0f}%)"
        if cpu is not None and cpu > float(self.options.get("busy_cpu", 60)):
            return f"CPU busy ({cpu:.0f}%)"
        return None

    # ---- the pass -------------------------------------------------------
    def _plan(self) -> list[tuple[str, str, dict]]:
        """What's stale, most important first: (what, kind, args)."""
        ctx, now = self.ctx, time.time()
        stale_after = float(self.options.get("stale_after", notes.STALE_AFTER))
        plan: list[tuple[str, str, dict]] = []

        block = notes.block_window(ctx, "current")
        if block:
            kind = f"recap:{int(block['start'])}"
            if notes.is_stale(ctx, kind, block["start"], block["end"], threshold=stale_after):
                plan.append(("recap", kind, {"block": block}))

        rep = ctx.productivity.report("today", False)
        kind = note_kind(rep)
        if notes.is_stale(ctx, kind, rep["range"]["start"], rep["range"]["end"], threshold=stale_after):
            plan.append(("productivity", kind, {}))

        # apps you used since the last pass, busiest first
        start, end, rkey = notes.range_window(ctx, "today")
        since = max(start, self._last - 60)
        used: dict[str, list] = {}
        for s in ctx.store.sessions(since, now):
            if s["afk"]:
                continue
            u = used.setdefault(s["app"], [0.0, s.get("exe")])
            u[0] += max(0.0, min(s["end"], now) - max(s["start"], since))
            u[1] = s.get("exe") or u[1]
        for app, (secs, exe) in sorted(used.items(), key=lambda kv: kv[1][0], reverse=True):
            if secs < 30:
                continue
            kind = notes.app_kind(app, rkey)
            if notes.is_stale(ctx, kind, start, end, app, threshold=stale_after):
                plan.append(("app", kind, {"label": app, "key": exe}))

        brief = ctx.store.insights(1)
        if (not brief or now - brief[0]["ts"] >= self.interval) and \
                notes.active_since(ctx, brief[0]["ts"] if brief else start, now) >= stale_after:
            plan.append(("brief", "hourly", {}))
        return plan

    async def run(self) -> None:
        reason = self._busy_reason()
        if reason:
            log.info("notes pass skipped: %s", reason)
            return
        llm = self.ctx.llm
        if not llm.reachable and not await llm.probe():
            return
        plan = await asyncio.to_thread(self._plan)
        self._last = time.time()
        limit = int(self.options.get("max_per_pass", 3))
        done = []
        for what, kind, args in plan[:limit]:
            if self._busy_reason():  # something heavy started mid-pass: stop here
                break
            try:
                if what == "recap":
                    ins = await notes.recap(self.ctx, args["block"])
                elif what == "productivity":
                    ins = await notes.productivity_note(self.ctx, "today")
                elif what == "app":
                    ins = await notes.app_note(self.ctx, args["label"], args["key"], "today")
                else:
                    briefing = self.ctx.analyzers.get("briefing")
                    ins = await briefing.generate("hourly") if briefing else None
            except Exception as exc:
                log.info("note %s failed: %s", kind, exc)
                continue
            if ins:
                done.append(kind)
        if plan:
            log.info("notes pass: rewrote %d of %d stale (%s)", len(done), len(plan), ", ".join(done) or "none")
