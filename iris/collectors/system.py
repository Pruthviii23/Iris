"""CPU and memory."""

from __future__ import annotations

import platform
import time

import psutil

from iris.core.plugin import Collector, Sample


def _cpu_name() -> str:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            return winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
    except Exception:
        return platform.processor() or "CPU"


class Cpu(Collector):
    id = "cpu"
    interval = 1.0
    description = "Total and per-thread CPU load"

    def setup(self) -> None:
        psutil.cpu_percent(percpu=True)  # prime the delta counters
        self._name = _cpu_name()

    def info(self) -> dict:
        freq = psutil.cpu_freq()
        return {
            "name": getattr(self, "_name", _cpu_name()),
            "cores": psutil.cpu_count(logical=False),
            "threads": psutil.cpu_count(logical=True),
            "base_mhz": round(freq.max) if freq else None,
        }

    def sample(self) -> Sample:
        per = psutil.cpu_percent(percpu=True)
        total = sum(per) / len(per) if per else 0.0
        m = {"cpu.total": round(total, 1)}
        return Sample(m, {"per": [round(p) for p in per]})


class Memory(Collector):
    id = "mem"
    interval = 2.0
    description = "Physical memory and page file"

    def info(self) -> dict:
        vm = psutil.virtual_memory()
        sw = psutil.swap_memory()
        return {"total": vm.total, "swap_total": sw.total}

    def sample(self) -> Sample:
        vm = psutil.virtual_memory()
        sw = psutil.swap_memory()
        return Sample(
            {
                "mem.used_pct": round(vm.percent, 1),
                "mem.used": float(vm.total - vm.available),
                "mem.swap_pct": round(sw.percent, 1),
            },
            {"total": vm.total, "available": vm.available, "swap_used": sw.used, "swap_total": sw.total},
        )


class Host(Collector):
    id = "host"
    interval = 30.0
    persist = False
    description = "Host identity and uptime"

    def info(self) -> dict:
        u = platform.uname()
        return {
            "hostname": u.node,
            "os": f"{u.system} {u.release}",
            "build": u.version,
            "boot": psutil.boot_time(),
        }

    def sample(self) -> Sample:
        return Sample({}, {"uptime": time.time() - psutil.boot_time(), "boot": psutil.boot_time()})
