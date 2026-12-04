"""Keeps the productivity score live, and lets the local model sort what rules can't.

Every minute: today's summary is pushed to the dashboard (the top-right card).
Every few minutes, if anything is unsorted: up to 24 activities (biggest first)
go to the model in one constrained-JSON request; its answers are remembered, so
each app, site or video is judged once. Your own choices always win over it.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time

from iris.core.plugin import Analyzer
from iris.productivity import CLASSIFY_SYSTEM, UNCATEGORIZED

log = logging.getLogger("iris.analyzers.productivity")


class ProductivityPulse(Analyzer):
    id = "productivity"
    interval = 60.0
    description = "Productivity score, deep work and the model sorting unknown activities"

    def available(self) -> bool:
        return getattr(self.ctx, "productivity", None) is not None

    async def start(self) -> None:
        self._next_sort = time.time() + float(self.options.get("first_sort_delay", 90))
        await asyncio.sleep(5)

    async def run(self) -> None:
        prod = self.ctx.productivity
        summary = await asyncio.to_thread(prod.report, "today", False)
        summary["history"] = await asyncio.to_thread(prod.history, 7)
        self.ctx.productivity_summary = summary
        self.ctx.bus.push({"type": "productivity", "summary": summary})
        if summary.get("pending") and self.ctx.llm is not None and time.time() >= self._next_sort:
            self._next_sort = time.time() + float(self.options.get("sort_every", 300))
            await self.sort()

    async def sort(self) -> int:
        prod, llm = self.ctx.productivity, self.ctx.llm
        if llm.busy or (not llm.reachable and not await llm.probe()):
            return 0
        items = await asyncio.to_thread(prod.pending, "today", 24)
        if not items:
            return 0
        cats = "\n".join(f"- {c['id']}: {c['about']}" for c in prod.rules.categories.values())
        lines = []
        for i, it in enumerate(items, 1):
            if it["kind"] == "site":
                lines.append(f"{i}. website {it['subject']}, page: \"{it['detail'][:90]}\"")
            else:
                lines.append(f"{i}. app \"{it['app']}\" ({it['subject']}), window: \"{it['detail'][:90]}\"")
        schema = {"type": "object", "properties": {str(i): {"type": "string", "enum": list(prod.rules.categories)}
                                                   for i in range(1, len(items) + 1)}}
        try:
            text = await llm.chat([{"role": "system", "content": CLASSIFY_SYSTEM.format(cats=cats)},
                                   {"role": "user", "content": "\n".join(lines)}], fmt=schema)
            answer = json.loads(text)
        except Exception as exc:
            log.info("sorting activities failed: %s", exc)
            return 0
        decided = {}
        for i, it in enumerate(items, 1):
            cat = answer.get(str(i))
            # "Can't tell" keeps the rule's default (a video stays entertainment, an
            # unknown app stays neutral), and is remembered so it isn't asked again.
            ok = cat in prod.rules.categories and cat != UNCATEGORIZED
            decided[it["key"]] = cat if ok else it["default"]
        await asyncio.to_thread(prod.remember, decided)
        log.info("model sorted %d activities", len(decided))
        return len(decided)
