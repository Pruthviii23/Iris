"""Processes, grouped by application (all chrome.exe instances become one row).

On Windows this reads every process with a single NtQuerySystemInformation
call: CPU time, private working set (Task Manager's "Memory" column), thread
count and disk I/O, without opening a handle to each process.
"""

from __future__ import annotations

import time
from collections import deque

import psutil

from iris.core import winapi
from iris.core.plugin import Collector, Sample

HIST = 60  # samples of per-app CPU history kept for sparklines
SKIP = {"system idle process", "idle", "memory compression", "registry", "secure system", ""}


class Processes(Collector):
    id = "procs"
    interval = 2.0
    description = "Per-application CPU, memory, disk I/O and threads"

    def setup(self) -> None:
        self.ncpu = psutil.cpu_count() or 1
        self.snap = winapi.process_snapshot()
        self.prev: dict[tuple[int, int], tuple[int, int, int]] = {}  # (pid, create) -> (cpu, rd, wr)
        self.prev_t = time.monotonic()
        self.hist: dict[str, deque] = {}
        self.seen: dict[str, float] = {}
        self.labels: dict[str, tuple[str, str | None]] = {}  # key -> (label, exe)
        # minute buckets for "who used what over the last hour"
        self.minutes: deque[tuple[int, dict[str, list[float]]]] = deque(maxlen=180)
        self._read()  # prime deltas

    def _read(self) -> list[tuple]:
        if self.snap is not None:
            return self.snap.read()
        rows = []
        for p in psutil.process_iter(["name", "num_threads", "memory_info", "cpu_times", "create_time", "io_counters"]):
            i = p.info
            ct = i.get("cpu_times")
            io = i.get("io_counters")
            rows.append((p.pid, i.get("name") or "", i.get("num_threads") or 0,
                         i["memory_info"].rss if i.get("memory_info") else 0,
                         int(((ct.user + ct.system) if ct else 0) * 1e7), int((i.get("create_time") or 0) * 1e7),
                         io.read_bytes if io else 0, io.write_bytes if io else 0))
        return rows

    def _label(self, key: str, name: str, pid: int) -> str:
        hit = self.labels.get(key)
        if hit:
            return hit[0]
        exe = None
        try:
            exe = psutil.Process(pid).exe()
        except Exception:
            pass
        label = winapi.file_description(exe or "") or name
        # Some descriptions are unhelpful ("Application", the exe name again).
        if not label or label.lower() in ("application", "app") or len(label) > 48:
            label = name
        self.labels[key] = (label, exe)
        return label

    def sample(self) -> Sample:
        now = time.time()
        mono = time.monotonic()
        dt = max(mono - self.prev_t, 1e-3)
        self.prev_t = mono
        cpu_scale = 100.0 / (dt * 1e7 * self.ncpu)

        groups: dict[str, dict] = {}
        cur: dict[tuple[int, int], tuple[int, int, int]] = {}
        total = 0
        for pid, name, threads, mem, cpu_t, create, rd, wr in self._read():
            key = name.lower()
            if pid == 0 or key in SKIP:
                continue
            total += 1
            ident = (pid, create)
            cur[ident] = (cpu_t, rd, wr)
            p = self.prev.get(ident)
            cpu = (cpu_t - p[0]) * cpu_scale if p else 0.0
            io = ((rd - p[1]) + (wr - p[2])) / dt if p else 0.0
            g = groups.get(key)
            if g is None:
                g = groups[key] = {"key": key, "name": name, "count": 0, "cpu": 0.0, "mem": 0, "io": 0.0,
                                   "threads": 0, "pid": pid, "started": create}
            g["count"] += 1
            g["cpu"] += max(cpu, 0.0)
            g["mem"] += mem
            g["io"] += max(io, 0.0)
            g["threads"] += threads
            if create and create < g["started"]:
                g["started"], g["pid"] = create, pid
        self.prev = cur

        for key, g in groups.items():
            g["cpu"] = round(g["cpu"], 1)
            g["io"] = round(g["io"])
            # FILETIME (100 ns since 1601) -> unix seconds
            g["started"] = g["started"] / 1e7 - 11644473600 if g["started"] else None
            g["label"] = self._label(key, g["name"], g["pid"])
            g["exe"] = self.labels[key][1]
            h = self.hist.get(key)
            if h is None:
                h = self.hist[key] = deque([0] * HIST, maxlen=HIST)
            h.append(g["cpu"])
            self.seen[key] = now
        for key in [k for k, t in self.seen.items() if now - t > 300]:
            self.hist.pop(key, None)
            self.seen.pop(key, None)

        self._bucket(now, groups)

        ranked = sorted(groups.values(), key=lambda g: g["cpu"], reverse=True)[:30]
        ranked += sorted(groups.values(), key=lambda g: g["mem"], reverse=True)[:30]
        ranked += sorted(groups.values(), key=lambda g: g["io"], reverse=True)[:10]
        rows = {g["key"]: g for g in ranked}
        for g in rows.values():
            g["hist"] = list(self.hist[g["key"]])
        return Sample(
            {"procs.count": float(total), "procs.apps": float(len(groups))},
            {"rows": list(rows.values()), "count": total, "apps": len(groups)},
        )

    def _bucket(self, now: float, groups: dict[str, dict]) -> None:
        minute = int(now // 60)
        if not self.minutes or self.minutes[-1][0] != minute:
            self.minutes.append((minute, {}))
        b = self.minutes[-1][1]
        for key, g in groups.items():
            s = b.get(key)
            if s is None:
                b[key] = [g["cpu"], 1, g["mem"]]
            else:
                s[0] += g["cpu"]
                s[1] += 1
                s[2] = max(s[2], g["mem"])

    def consumers(self, minutes: int = 60, top: int = 8) -> list[dict]:
        """Heaviest apps over the last N minutes: average CPU % and peak memory."""
        cutoff = int(time.time() // 60) - minutes
        acc: dict[str, list[float]] = {}
        n_buckets = 0
        for minute, b in list(self.minutes):
            if minute < cutoff:
                continue
            n_buckets += 1
            for key, (s, n, mem) in b.items():
                a = acc.setdefault(key, [0.0, 0, 0])
                a[0] += s / n
                a[1] += 1
                a[2] = max(a[2], mem)
        rows = [
            {"app": self.labels.get(k, (k,))[0], "exe": k, "cpu_avg": round(a[0] / max(n_buckets, 1), 2), "mem_peak": a[2]}
            for k, a in acc.items()
        ]
        rows.sort(key=lambda r: r["cpu_avg"], reverse=True)
        top_cpu = rows[:top]
        top_mem = sorted(rows, key=lambda r: r["mem_peak"], reverse=True)[:top]
        return [dict(r) for r in {r["exe"]: r for r in top_cpu + top_mem}.values()]
