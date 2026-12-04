"""Signals from metrics: hard limits that held, and departures from this PC's own normal.

Two layers, deliberately simple and explainable:
  1. Sustained thresholds  "memory above 90% for 30 s"
  2. Baseline deviation    an EWMA mean/variance per metric (about a 30 min memory);
                           a reading several standard deviations above *your* normal,
                           held for 15 s and large in absolute terms, raises a signal.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

from iris.core.plugin import Analyzer


def _fmt_rate(b: float) -> str:
    for unit in ("B/s", "KB/s", "MB/s", "GB/s"):
        if b < 1024:
            return f"{b:.0f} {unit}" if unit == "B/s" else f"{b:.1f} {unit}"
        b /= 1024
    return f"{b:.1f} TB/s"


@dataclass
class Limit:
    key: str
    above: float
    hold: float  # seconds
    severity: str
    title: str
    cooldown: float = 1800


@dataclass
class Baseline:
    key: str
    label: str
    floor: float  # ignore deviations below this absolute value
    fmt: str = "pct"
    mean: float = 0.0
    var: float = 0.0
    n: int = 0
    streak: int = 0


LIMITS = [
    Limit("cpu.total", 90, 60, "warn", "CPU held above 90% for a minute"),
    Limit("mem.used_pct", 90, 30, "warn", "Memory above 90%"),
    Limit("mem.used_pct", 96, 10, "crit", "Memory nearly exhausted", 900),
    Limit("gpu.temp", 85, 30, "warn", "GPU running hot"),
    Limit("gpu.vram_pct", 95, 30, "warn", "GPU memory nearly full"),
]


class Anomaly(Analyzer):
    id = "anomaly"
    interval = 5.0
    description = "Sustained limits and deviations from this machine's normal"

    async def start(self) -> None:
        self.alpha = float(self.options.get("alpha", 0.003))
        self.z = float(self.options.get("z", 4.0))
        self.over_since: dict[int, float] = {}
        self.baselines = [
            Baseline("cpu.total", "CPU load", 35),
            Baseline("gpu.util", "GPU load", 40),
            Baseline("disk.read", "Disk reads", 80 * 2**20, "rate"),
            Baseline("disk.write", "Disk writes", 80 * 2**20, "rate"),
            Baseline("net.recv", "Download traffic", 8 * 2**20, "rate"),
            Baseline("net.sent", "Upload traffic", 4 * 2**20, "rate"),
        ]

    def _culprits(self, n: int = 3) -> str:
        msg = self.ctx.bus.latest.get("procs")
        if not msg or not msg.get("d"):
            return ""
        rows = sorted(msg["d"]["rows"], key=lambda r: r["cpu"], reverse=True)[:n]
        rows = [r for r in rows if r["cpu"] >= 1]
        return ", ".join(f"{r['label']} ({r['cpu']:.0f}%)" for r in rows)

    async def run(self) -> None:
        bus, now = self.ctx.bus, time.time()

        for i, lim in enumerate(LIMITS):
            v = bus.value(lim.key)
            if v is None or v <= lim.above:
                self.over_since.pop(i, None)
                continue
            since = self.over_since.setdefault(i, now)
            if now - since >= lim.hold:
                body = None
                if lim.key.startswith("cpu") or lim.key.startswith("mem"):
                    top = self._top_mem() if lim.key.startswith("mem") else self._culprits()
                    body = f"Largest: {top}" if top else None
                self.ctx.emit("limit", lim.severity, lim.title, body,
                              {"key": lim.key, "value": v}, key=f"limit:{i}", cooldown=lim.cooldown)

        for b in self.baselines:
            vals = bus.window(b.key, self.interval)
            if not vals:
                continue
            x = sum(vals) / len(vals)
            if b.n >= 60:
                sd = math.sqrt(max(b.var, 1e-9))
                z = (x - b.mean) / sd if sd > 0 else 0
                if z > self.z and x > b.floor:
                    b.streak += 1
                else:
                    b.streak = 0
                if b.streak == 3:
                    shown = f"{x:.0f}%" if b.fmt == "pct" else _fmt_rate(x)
                    typical = f"{b.mean:.0f}%" if b.fmt == "pct" else _fmt_rate(b.mean)
                    body = f"{shown} against a typical {typical}."
                    if b.key in ("cpu.total", "gpu.util"):
                        c = self._culprits()
                        body += f" Busiest: {c}." if c else ""
                    self.ctx.emit("anomaly", "info", f"{b.label} well above normal", body,
                                  {"key": b.key, "value": x, "mean": b.mean, "z": round(z, 1)},
                                  key=f"base:{b.key}", cooldown=900)
                # Don't let a spike teach the baseline that spikes are normal.
                if b.streak:
                    continue
            d = x - b.mean
            b.mean += self.alpha * d if b.n >= 60 else d / (b.n + 1)
            b.var = (1 - self.alpha) * (b.var + self.alpha * d * d) if b.n >= 60 else b.var + (d * d - b.var) / (b.n + 1)
            b.n += 1

        vols = bus.latest.get("volumes")
        if vols and vols.get("d"):
            for v in vols["d"]:
                if v["pct"] >= 92:
                    self.ctx.emit("limit", "warn", f"Drive {v['mount']} is {v['pct']:.0f}% full",
                                  f"{v['free'] / 2**30:.1f} GB free.", {"mount": v["mount"]},
                                  key=f"vol:{v['mount']}", cooldown=86400)

    def _top_mem(self, n: int = 3) -> str:
        msg = self.ctx.bus.latest.get("procs")
        if not msg or not msg.get("d"):
            return ""
        rows = sorted(msg["d"]["rows"], key=lambda r: r["mem"], reverse=True)[:n]
        return ", ".join(f"{r['label']} ({r['mem'] / 2**30:.1f} GB)" for r in rows)
