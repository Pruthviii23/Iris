"""The runner watching itself: its own CPU and memory, plugin timings, store size.
If Iris ever becomes the thing slowing the PC down, this is where it shows."""

from __future__ import annotations

import psutil

from iris.core.plugin import Collector, Sample


class Runner(Collector):
    id = "runner"
    interval = 5.0
    description = "Iris's own CPU, memory and plugin timings"

    def setup(self) -> None:
        self.p = psutil.Process()
        self.p.cpu_percent(None)
        self.ncpu = psutil.cpu_count() or 1

    def sample(self) -> Sample:
        with self.p.oneshot():
            cpu = self.p.cpu_percent(None) / self.ncpu
            rss = self.p.memory_info().rss
            threads = self.p.num_threads()
        return Sample(
            {"runner.cpu": round(cpu, 2), "runner.mem": float(rss)},
            {
                "cpu": round(cpu, 2), "mem": rss, "threads": threads,
                "db_bytes": self.ctx.store.size_bytes(),
                "plugins": [s.as_dict() for s in self.ctx.status.values()],
                "llm": self.ctx.llm.state() if self.ctx.llm else {"enabled": False},
            },
        )
