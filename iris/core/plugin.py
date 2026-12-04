"""The two extension points: Collector and Analyzer.

Adding a capability means adding one file under iris/collectors or
iris/analyzers that defines a subclass. Discovery is automatic
(see registry.py); nothing else needs editing.

Collector contract
------------------
    class Thing(Collector):
        id = "thing"            # unique, used in metric keys and the UI
        interval = 2.0          # seconds between samples
        def sample(self) -> Sample:
            return Sample(metrics={"thing.load": 0.42}, detail={...})

`metrics` are flat floats. They feed sparklines, history (SQLite) and
anomaly detection for free. Name them "<id>.<name>".
`detail` is any JSON-serialisable structure for the panel that renders it.
It is streamed live but never stored.

`sample()` runs in a worker thread, so blocking calls are fine. Keep it
cheap: the runner's own cost is shown on the dashboard.

Analyzer contract
-----------------
    class Watch(Analyzer):
        id = "watch"
        interval = 60.0
        async def run(self) -> None:
            ...  # read self.ctx.bus / self.ctx.store, emit events/suggestions
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .runtime import Context


@dataclass
class Sample:
    metrics: dict[str, float] = field(default_factory=dict)
    detail: Any = None


class Collector:
    id: str = ""
    interval: float = 1.0
    #: write metrics into long-term history
    persist: bool = True
    #: shown in the UI's runner panel
    description: str = ""

    def __init__(self, ctx: "Context", options: dict[str, Any] | None = None):
        self.ctx = ctx
        self.options = options or {}

    def available(self) -> bool:
        """Return False to disable cleanly (missing hardware, wrong OS)."""
        return True

    def setup(self) -> None:
        """One-off initialisation, called in a worker thread."""

    def sample(self) -> Sample:
        raise NotImplementedError

    def info(self) -> dict[str, Any]:
        """Static facts sent once to the UI on connect (model names, totals)."""
        return {}


class Analyzer:
    id: str = ""
    interval: float = 60.0
    description: str = ""

    def __init__(self, ctx: "Context", options: dict[str, Any] | None = None):
        self.ctx = ctx
        self.options = options or {}

    def available(self) -> bool:
        return True

    async def start(self) -> None:
        """Called once before the first run."""

    async def run(self) -> None:
        raise NotImplementedError
