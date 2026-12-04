"""The local model reads a compact digest of the last hour and writes a short brief.
The same digest grounds free-form questions from the dashboard's Ask box."""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import time

from iris.core.plugin import Analyzer

log = logging.getLogger("iris.briefing")

SYSTEM_BRIEF = """You are Iris, a quiet analyst that lives on the user's Windows PC and watches its health and usage.
You receive a factual digest. Write 3 to 5 observations the user would actually want to know.
Rules:
- One line each, starting with "- ". At most 22 words per line.
- Lead with the most useful or unusual point. Use concrete numbers from the digest.
- Prefer causes and suggestions over restating numbers.
- Never invent facts not in the digest. If things are unremarkable, say so in one line.
- Don't remark on away time or app-switch counts, and don't guess at problems the numbers don't show.
- No greeting, no heading, no closing remark."""

SYSTEM_ASK = """You are Iris, a concise assistant that lives on the user's Windows PC.
Answer using the live digest below when relevant; say plainly when the digest doesn't contain the answer.
Be brief and specific. Plain text, short paragraphs or "- " bullets. No headings."""


def _rate(b: float) -> str:
    return f"{b / 2**20:.1f} MB/s"


def _dur(s: float) -> str:
    h, m = divmod(int(s) // 60, 60)
    return f"{h}h {m:02d}m" if h else f"{m}m"


def _hist_summary(ctx, keys: list[str], seconds: int) -> dict[str, tuple[float, float]]:
    end = time.time()
    h = ctx.store.history(keys, end - seconds, end, points=1)
    out = {}
    for k in keys:
        avgs = [v for v in h["series"][k]["avg"] if v is not None]
        maxs = [v for v in h["series"][k]["max"] if v is not None]
        if avgs:
            out[k] = (sum(avgs) / len(avgs), max(maxs))
    return out


def activity_summary(ctx, start: float, end: float) -> dict:
    sessions = ctx.store.sessions(start, end)
    apps: dict[str, float] = {}
    active = away = 0.0
    switches = 0
    prev = None
    for s in sessions:
        d = min(s["end"], end) - max(s["start"], start)
        if d <= 0:
            continue
        if s["afk"]:
            away += d
            continue
        active += d
        apps[s["app"]] = apps.get(s["app"], 0) + d
        if prev and prev != s["app"]:
            switches += 1
        prev = s["app"]
    top = sorted(apps.items(), key=lambda kv: kv[1], reverse=True)
    return {"active": active, "away": away, "switches": switches, "apps": top}


def build_digest(ctx) -> str:
    now = time.time()
    lines = [f"Now: {dt.datetime.now():%A %d %B %Y, %H:%M}."]
    host = ctx.collectors.get("host")
    cpu = ctx.collectors.get("cpu")
    gpu = ctx.collectors.get("gpu")
    if host and cpu:
        hi, ci = host.info(), cpu.info()
        up = now - hi["boot"]
        lines.append(f"Machine: {hi['hostname']}, {hi['os']}, {ci['name']} ({ci['threads']} threads), up {_dur(up)}.")
    if gpu:
        lines.append(f"GPU: {gpu.info().get('name', 'unknown')}.")

    m = _hist_summary(ctx, ["cpu.total", "mem.used_pct", "gpu.util", "gpu.temp", "disk.read", "disk.write", "net.recv", "net.sent"], 3600)
    if m:
        parts = []
        for k, label, f in (
            ("cpu.total", "CPU", "{:.0f}%"), ("mem.used_pct", "Memory", "{:.0f}%"), ("gpu.util", "GPU", "{:.0f}%"),
            ("gpu.temp", "GPU temp", "{:.0f}C"),
        ):
            if k in m:
                parts.append(f"{label} avg {f.format(m[k][0])} peak {f.format(m[k][1])}")
        for k, label in (("disk.read", "disk read"), ("disk.write", "disk write"), ("net.recv", "download"), ("net.sent", "upload")):
            if k in m:
                parts.append(f"{label} avg {_rate(m[k][0])} peak {_rate(m[k][1])}")
        lines.append("Last hour: " + "; ".join(parts) + ".")

    procs = ctx.collectors.get("procs")
    if procs:
        rows = procs.consumers(60, top=6)
        if rows:
            lines.append("Heaviest apps last hour: " + "; ".join(
                f"{r['app']} cpu {r['cpu_avg']:.1f}% mem peak {r['mem_peak'] / 2**30:.1f}GB" for r in rows) + ".")

    midnight = dt.datetime.combine(dt.date.today(), dt.time()).timestamp()
    a = activity_summary(ctx, midnight, now)
    if a["active"]:
        apps = ", ".join(f"{name} {_dur(sec)}" for name, sec in a["apps"][:6])
        lines.append(f"Today: active {_dur(a['active'])}, away {_dur(a['away'])}, {a['switches']} app switches. Focus time by app: {apps}.")
    hour = activity_summary(ctx, now - 3600, now)
    if hour["active"]:
        lines.append("Last hour focus: " + ", ".join(f"{n} {_dur(s)}" for n, s in hour["apps"][:4]) + ".")

    evs = ctx.store.events(now - 6 * 3600, 8)
    if evs:
        lines.append("Signals (last 6h): " + "; ".join(
            f"{dt.datetime.fromtimestamp(e['ts']):%H:%M} {e['title']}" + (f" ({e['body']})" if e["body"] else "") for e in evs) + ".")
    if ctx.suggestions:
        lines.append("Open suggestions: " + "; ".join(s["title"] for s in ctx.suggestions.values()) + ".")
    return "\n".join(lines)


class Briefing(Analyzer):
    id = "briefing"
    interval = 3600.0
    description = "Hourly written brief from the local model"

    def available(self) -> bool:
        return self.ctx.llm is not None

    async def start(self) -> None:
        self._lock = asyncio.Lock()
        # Let some history accumulate before the first brief.
        await asyncio.sleep(float(self.options.get("first_run_delay", 240)))

    async def run(self) -> None:
        await self.generate("hourly")

    async def generate(self, kind: str = "manual") -> dict | None:
        llm = self.ctx.llm
        if self._lock.locked():
            return None
        async with self._lock:
            if not llm.reachable and not await llm.probe():
                return None
            digest = await asyncio.to_thread(build_digest, self.ctx)
            self.ctx.bus.push({"type": "brief_status", "busy": True})
            try:
                text = await llm.chat([
                    {"role": "system", "content": SYSTEM_BRIEF},
                    {"role": "user", "content": digest},
                ])
            finally:
                self.ctx.bus.push({"type": "brief_status", "busy": False})
            text = "\n".join(l.strip() for l in text.splitlines() if l.strip())
            ins = self.ctx.store.add_insight(kind, llm.model, text)
            self.ctx.bus.push({"type": "insight", "insight": ins})
            return ins
