"""Short notes written by the local model: session recaps and per-app summaries.

Both are grounded in a digest built from lenses (see iris/lenses), cached in the
insights table under a `kind` key, and pushed live to the dashboard when written.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import time
from typing import Any

from iris.lenses import blocks
from iris.lenses.base import dur, hhmm

log = logging.getLogger("iris.notes")

RECAP_SYSTEM = """You write a short recap for someone sitting back down at their PC.
You get a factual digest of their last session: apps, sites, projects, searches, prompts.
Write in second person, plain and specific: infer what they were working on from page titles,
file names, projects and prompts, and name them. Don't list durations for everything.
Format exactly:
<2 or 3 sentences on what they were doing, most important first>
Pick up: <one concrete suggestion for where to continue>
At most 75 words. No greeting, no heading, no bullet points. Never invent details."""

APP_SYSTEM = """You summarise what someone did in one application during a period, from a factual digest.
Speak to them directly: always "you", never "they" or "the user".
Describe the activity, not the bookkeeping: infer what they were working on, reading, watching or
searching for from the page titles, file names, projects and prompts. Mention a site or project
by name when it matters; only give a duration for the main thing.
Second person, 2 or 3 sentences, at most 55 words.
Don't mention dates, the period, "focus time", "unmatched tabs" or "local files".
No greeting, no heading, no bullet points. Never invent details."""

_locks: dict[str, asyncio.Lock] = {}


def block_window(ctx, which: str = "last") -> dict[str, Any] | None:
    """The current block, or the last finished one before it (ignoring tiny ones)."""
    now = time.time()
    bl = [b for b in blocks(ctx.store, now - 14 * 86400, now) if b["active"] >= 120]
    if not bl:
        return None
    from iris.lenses import BREAK

    live = now - bl[-1]["end"] <= BREAK
    if which == "current":
        return bl[-1] if live else None
    prev = bl[:-1] if live else bl
    prev = [b for b in prev if b["active"] >= 300]
    return prev[-1] if prev else None


def describe(block: dict) -> str:
    s = dt.datetime.fromtimestamp(block["start"])
    e = dt.datetime.fromtimestamp(block["end"])
    day = "today" if s.date() == dt.date.today() else ("yesterday" if (dt.date.today() - s.date()).days == 1 else s.strftime("%A %d %B"))
    span = f"{hhmm(block['start'])} to {hhmm(block['end'])}" + ("" if s.date() == e.date() else " (next day)")
    return f"{day}, {span}, {dur(block['active'])} active"


def recap_digest(ctx, block: dict) -> str:
    lines = [f"Session: {describe(block)}."]
    covered = set()
    for a in block["apps"][:7]:
        if a["seconds"] < 30:
            continue
        rep = ctx.lenses.report(a["app"], a.get("key"), block["start"], block["end"])
        lens = ctx.lenses.find(rep["key"], a["app"])
        covered.add(lens.id)
        lines.append(f"{a['app']} ({dur(a['seconds'])}): {lens.digest(rep)}")
    # apps that leave no focus trail (Claude Code runs inside terminals/editors)
    for lens, spec in ctx.lenses.launchers():
        if lens.id in covered:
            continue
        rep = ctx.lenses.report(lens.labels[0] if lens.labels else spec["label"], lens.exes[0] if lens.exes else None,
                                block["start"], block["end"])
        if rep["groups"] and rep["lens"] == lens.id and rep["total"] >= 60:
            lines.append(f"{spec['label']} ({dur(rep['total'])}): {lens.digest(rep)}")
    return "\n".join(lines)


def app_digest(ctx, report: dict) -> str:
    lens = ctx.lenses.find(report["key"], report["app"])
    r = report["range"]
    return (f"App: {report['app']}. Period: {hhmm(r['start'])} to {hhmm(r['end'])} "
            f"({dt.datetime.fromtimestamp(r['start']):%A %d %B}). Focus time {dur(report['total'])}.\n"
            + lens.digest(report))


async def write(ctx, kind: str, system: str, digest: str) -> dict | None:
    """Ask the model, store the result under `kind`, push it live. One at a time per kind."""
    llm = ctx.llm
    if llm is None:
        return None
    lock = _locks.setdefault(kind, asyncio.Lock())
    if lock.locked():
        return None
    async with lock:
        if not llm.reachable and not await llm.probe():
            return None
        ctx.bus.push({"type": "note_status", "kind": kind, "busy": True})
        try:
            text = await llm.chat([{"role": "system", "content": system}, {"role": "user", "content": digest}])
        finally:
            ctx.bus.push({"type": "note_status", "kind": kind, "busy": False})
        text = "\n".join(l.strip() for l in text.splitlines() if l.strip())
        ins = ctx.store.add_insight(kind, llm.model, text)
        ctx.bus.push({"type": "note", "note": ins})
        return ins


async def recap(ctx, block: dict) -> dict | None:
    digest = await asyncio.to_thread(recap_digest, ctx, block)
    return await write(ctx, f"recap:{int(block['start'])}", RECAP_SYSTEM, digest)


# ---- ranges and freshness -------------------------------------------------
# A note is stale when there has been enough new activity in its scope since it
# was written. One rule, used by the background writer (analyzers/autonotes.py)
# and by the dashboard when a view opens.

STALE_AFTER = 180.0  # seconds of new activity


def range_window(ctx, rng: str) -> tuple[float, float, str]:
    """(start, end, key) for today | week | session | day:YYYY-MM-DD | block:<start>."""
    now = time.time()
    today = dt.date.today()
    midnight = dt.datetime.combine(today, dt.time()).timestamp()
    if rng == "today":
        return midnight, now, f"today:{today.isoformat()}"
    if rng == "week":
        return now - 7 * 86400, now, f"week:{today.isoformat()}"
    if rng == "session":
        b = block_window(ctx, "current")
        s = b["start"] if b else max(midnight, now - 3 * 3600)
        return s, now, f"block:{int(s)}"
    if rng.startswith("day:"):
        d = dt.date.fromisoformat(rng.split(":", 1)[1])
        s = dt.datetime.combine(d, dt.time()).timestamp()
        return s, min(now, s + 86400), f"day:{d.isoformat()}"
    if rng.startswith("block:"):
        s = float(rng.split(":", 1)[1])
        bl = [b for b in blocks(ctx.store, s - 1, now) if abs(b["start"] - s) < 1]
        e = bl[0]["end"] if bl else min(now, s + 86400)
        return s, e, f"block:{int(s)}"
    raise ValueError("range must be today, session, week, day:<date> or block:<start>")


def active_since(ctx, since: float, end: float, app: str | None = None) -> float:
    """Seconds of non-away focus between `since` and `end` (optionally in one app)."""
    total = 0.0
    for s in ctx.store.sessions(since, end, app=app):
        if not s["afk"]:
            total += max(0.0, min(s["end"], end) - max(s["start"], since))
    return total


def is_stale(ctx, kind: str, start: float, end: float, app: str | None = None,
             threshold: float = STALE_AFTER) -> bool:
    note = ctx.store.insight(kind)
    since = max(start, note["ts"]) if note else start
    return active_since(ctx, since, end, app) >= threshold


def app_kind(label: str, rkey: str) -> str:
    return f"app:{label}:{rkey}"


async def app_note(ctx, label: str, key: str | None, rng: str) -> dict | None:
    start, end, rkey = range_window(ctx, rng)
    rep = await asyncio.to_thread(ctx.lenses.report, label, key, start, end)
    if not rep["total"] and not rep["groups"]:
        return None
    return await write(ctx, app_kind(label, rkey), APP_SYSTEM, app_digest(ctx, rep))


async def productivity_note(ctx, rng: str) -> dict | None:
    from iris.productivity import NOTE_SYSTEM, note_kind

    prod = ctx.productivity
    rep = await asyncio.to_thread(prod.report, rng, True)
    if not rep["total"]:
        return None
    return await write(ctx, note_kind(rep), NOTE_SYSTEM, prod.digest(rep))
