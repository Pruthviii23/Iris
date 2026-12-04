"""Writes a recap of your last session once it's over (after a break of 45+ min,
or when the PC is next used), so it's waiting for you when you sit back down."""

from __future__ import annotations

import asyncio

from iris import notes
from iris.core.plugin import Analyzer


class Recap(Analyzer):
    id = "recap"
    interval = 300.0
    description = "Recap of your last session, written by the local model"

    def available(self) -> bool:
        return self.ctx.llm is not None

    async def start(self) -> None:
        await asyncio.sleep(float(self.options.get("first_run_delay", 45)))

    async def run(self) -> None:
        block = await asyncio.to_thread(notes.block_window, self.ctx, "last")
        if block and not self.ctx.store.insight(f"recap:{int(block['start'])}"):
            await notes.recap(self.ctx, block)
