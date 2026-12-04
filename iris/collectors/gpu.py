"""NVIDIA GPU via NVML (pip install nvidia-ml-py). Disabled cleanly if absent."""

from __future__ import annotations

from iris.core.plugin import Collector, Sample

try:
    import pynvml
except Exception:  # pragma: no cover
    pynvml = None


class Gpu(Collector):
    id = "gpu"
    interval = 2.0
    description = "GPU load, VRAM, temperature and power (NVIDIA)"

    def available(self) -> bool:
        if pynvml is None:
            return False
        try:
            pynvml.nvmlInit()
            return pynvml.nvmlDeviceGetCount() > 0
        except Exception:
            return False

    def setup(self) -> None:
        self.h = pynvml.nvmlDeviceGetHandleByIndex(int(self.options.get("index", 0)))

    def info(self) -> dict:
        try:
            h = pynvml.nvmlDeviceGetHandleByIndex(0)
            name = pynvml.nvmlDeviceGetName(h)
            mem = pynvml.nvmlDeviceGetMemoryInfo(h)
            try:
                plimit = pynvml.nvmlDeviceGetEnforcedPowerLimit(h) / 1000
            except Exception:
                plimit = None
            return {"name": name if isinstance(name, str) else name.decode(), "vram_total": mem.total, "power_limit": plimit}
        except Exception:
            return {}

    def sample(self) -> Sample:
        h = self.h
        util = pynvml.nvmlDeviceGetUtilizationRates(h)
        mem = pynvml.nvmlDeviceGetMemoryInfo(h)
        m = {
            "gpu.util": float(util.gpu),
            "gpu.vram_pct": round(mem.used / mem.total * 100, 1),
        }
        d = {"vram_used": mem.used, "vram_total": mem.total}
        try:
            m["gpu.temp"] = float(pynvml.nvmlDeviceGetTemperature(h, pynvml.NVML_TEMPERATURE_GPU))
        except Exception:
            pass
        try:
            m["gpu.power"] = round(pynvml.nvmlDeviceGetPowerUsage(h) / 1000, 1)
        except Exception:
            pass
        try:
            d["fan"] = pynvml.nvmlDeviceGetFanSpeed(h)
        except Exception:
            pass
        try:
            d["clock"] = pynvml.nvmlDeviceGetClockInfo(h, pynvml.NVML_CLOCK_GRAPHICS)
        except Exception:
            pass
        return Sample(m, d)
