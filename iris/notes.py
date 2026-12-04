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
