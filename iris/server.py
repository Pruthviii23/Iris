"""HTTP + WebSocket API, and the static dashboard. Binds to localhost only."""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import os
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from iris import __version__
from iris.analyzers.briefing import SYSTEM_ASK, activity_summary, build_digest
from iris.core.runtime import Context

WEB = Path(__file__).parent / "web"


def _dumps(obj) -> str:
    return json.dumps(obj, separators=(",", ":"), default=str)


class Ask(BaseModel):
    q: str


class Act(BaseModel):
    id: str
    action: int = 0


def create_app(ctx: Context) -> FastAPI:
    app = FastAPI(title="Iris", version=__version__, docs_url="/api/docs", redoc_url=None)

    def hello() -> dict:
        now = time.time()
        return {
            "type": "hello",
            "version": __version__,
            "started": ctx.started,
            "info": ctx.collector_info(),
            "series": ctx.bus.snapshot(300),
            "latest": list(ctx.bus.latest.values()),
            "events": ctx.store.events(now - 86400, 40),
            "insights": ctx.store.insights(6),
            "suggestions": list(ctx.suggestions.values()),
            "llm": ctx.llm.state() if ctx.llm else {"enabled": False},
        }

    @app.websocket("/ws")
    async def ws(sock: WebSocket):
        await sock.accept()
        q = ctx.bus.subscribe()
        try:
            await sock.send_text(_dumps(hello()))
            while True:
                msg = await q.get()
                await sock.send_text(_dumps(msg))
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            ctx.bus.unsubscribe(q)

    @app.get("/api/history")
    async def history(keys: str, range: int = 3600, points: int = 600):
        ks = [k for k in keys.split(",") if k]
        end = time.time()
        if range <= ctx.bus.ring_seconds:
            out = {}
            for k in ks:
                ring = ctx.bus.rings.get(k)
                ts, vs = ring.since(end - range) if ring else ([], [])
                out[k] = [ts, vs]
            return {"mode": "live", "series": out}
        data = await asyncio.to_thread(ctx.store.history, ks, end - range, end, points)
        return {"mode": "stored", **data}

    @app.get("/api/activity")
    async def activity(date: str | None = None):
        day = dt.date.fromisoformat(date) if date else dt.date.today()
        start = dt.datetime.combine(day, dt.time()).timestamp()
        end = start + 86400
        sessions = await asyncio.to_thread(ctx.store.sessions, start, end)
        summary = await asyncio.to_thread(activity_summary, ctx, start, min(end, time.time()))
        return {"date": day.isoformat(), "start": start, "sessions": sessions, "summary": summary}

    @app.get("/api/events")
    async def events(hours: float = 24, limit: int = 100):
        return ctx.store.events(time.time() - hours * 3600, limit)

    @app.get("/api/status")
    async def status():
        return {"plugins": [s.as_dict() for s in ctx.status.values()], "llm": ctx.llm.state() if ctx.llm else None}

    @app.get("/api/digest")
    async def digest():
        return {"text": await asyncio.to_thread(build_digest, ctx)}

    @app.post("/api/brief")
    async def brief():
        b = ctx.analyzers.get("briefing")
        if b is None:
            raise HTTPException(503, "Local model is disabled")
        try:
            ins = await b.generate("manual")
        except Exception as exc:
            raise HTTPException(502, f"Model error: {exc}")
        if ins is None:
            raise HTTPException(503, ctx.llm.last_error or "A brief is already being written")
        return ins

    @app.post("/api/ask")
    async def ask(body: Ask):
        if ctx.llm is None:
            raise HTTPException(503, "Local model is disabled")
        q = body.q.strip()[:2000]
        if not q:
            raise HTTPException(400, "Empty question")
        digest = await asyncio.to_thread(build_digest, ctx)
        messages = [
            {"role": "system", "content": SYSTEM_ASK + "\n\nDigest:\n" + digest},
            {"role": "user", "content": q},
        ]

        async def gen():
            try:
                async for piece in ctx.llm.stream(messages, ctx.llm.ask_model):
                    yield piece
            except Exception as exc:
                yield f"\n[{ctx.llm.last_error or exc}]"

        return StreamingResponse(gen(), media_type="text/plain; charset=utf-8")

    @app.post("/api/act")
    async def act(body: Act):
        # Only targets the advisor itself proposed can be opened: no arbitrary paths.
        s = ctx.suggestions.get(body.id)
        if not s or body.action >= len(s.get("actions", [])):
            raise HTTPException(404, "Unknown suggestion")
        target = s["actions"][body.action]["target"]
        try:
            os.startfile(target)  # opens a folder or a Settings page; never deletes
        except OSError as exc:
            raise HTTPException(500, str(exc))
        return JSONResponse({"ok": True})

    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
    return app
