"""Disk throughput, network throughput, and volume capacity."""

from __future__ import annotations

import time

import psutil

from iris.core.plugin import Collector, Sample


class _Rate:
    """Turns monotonically increasing counters into per-second rates."""

    def __init__(self):
        self.prev: dict[str, float] | None = None
        self.t = 0.0

    def update(self, counters: dict[str, float]) -> dict[str, float]:
        now = time.monotonic()
        out = {}
        if self.prev is not None:
            dt = max(now - self.t, 1e-3)
            for k, v in counters.items():
                out[k] = max(0.0, (v - self.prev.get(k, v)) / dt)
        self.prev, self.t = counters, now
        return out


class Disk(Collector):
    id = "disk"
    interval = 1.0
    description = "Read and write throughput across all physical disks"

    def setup(self) -> None:
        self.rate = _Rate()
        self._read()

    def _read(self) -> dict[str, float]:
        c = psutil.disk_io_counters()
        if c is None:
            return {}
        return self.rate.update({"read": c.read_bytes, "write": c.write_bytes, "busy": getattr(c, "busy_time", 0)})

    def sample(self) -> Sample:
        r = self._read()
        return Sample({"disk.read": round(r.get("read", 0)), "disk.write": round(r.get("write", 0))})


class Network(Collector):
    id = "net"
    interval = 1.0
    description = "Network receive and send rates across all adapters"

    def setup(self) -> None:
        self.rate = _Rate()
        self._read()

    def _read(self) -> dict[str, float]:
        c = psutil.net_io_counters()
        return self.rate.update({"recv": c.bytes_recv, "sent": c.bytes_sent})

    def info(self) -> dict:
        up = [n for n, s in psutil.net_if_stats().items() if s.isup and "loopback" not in n.lower()]
        return {"adapters": up}

    def sample(self) -> Sample:
        r = self._read()
        return Sample({"net.recv": round(r.get("recv", 0)), "net.sent": round(r.get("sent", 0))})


class Volumes(Collector):
    id = "volumes"
    interval = 60.0
    description = "Capacity of each mounted volume"

    def sample(self) -> Sample:
        vols = []
        metrics = {}
        for p in psutil.disk_partitions(all=False):
            if "cdrom" in p.opts or not p.fstype:
                continue
            try:
                u = psutil.disk_usage(p.mountpoint)
            except (PermissionError, OSError):
                continue
            letter = p.mountpoint.rstrip("\\:/") or p.mountpoint
            vols.append({"mount": p.mountpoint, "fs": p.fstype, "total": u.total, "used": u.used, "free": u.free, "pct": u.percent})
            metrics[f"volumes.{letter.lower()}_pct"] = u.percent
        return Sample(metrics, vols)
