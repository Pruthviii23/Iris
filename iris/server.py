"""HTTP + WebSocket API, and the static dashboard. Binds to localhost only."""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import os
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from iris import __version__, notes
from iris.productivity import NOTE_SYSTEM
from iris.analyzers.briefing import SYSTEM_ASK, activity_summary, build_digest
from iris.core.runtime import Context
from iris.lenses import blocks

WEB = Path(__file__).parent / "web"


def _dumps(obj) -> str:
    return json.dumps(obj, separators=(",", ":"), default=str)


class Ask(BaseModel):
    q: str


class Act(BaseModel):
    id: str
    action: int = 0


class Launch(BaseModel):
    id: str


class Choice(BaseModel):
    key: str  # an activity key, e.g. "site:youtube.com" or "site:youtube.com|<page title>"
    category: str | None = None  # None forgets your choice


class NoteReq(BaseModel):
    label: str | None = None
    key: str | None = None
    range: str = "today"
    which: str = "last"


def create_app(ctx: Context) -> FastAPI:
    app = FastAPI(title="Iris", version=__version__, docs_url="/api/docs", redoc_url=None)
    port = ctx.cfg["server"]["port"]
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    origins = {f"http://{h}" for h in hosts}

    @app.middleware("http")
    async def guard(request: Request, call_next):
        # Only this machine's own dashboard may talk to Iris: refuse foreign Host
        # headers (DNS rebinding) and cross-site writes (a web page POSTing here).
        if request.headers.get("host") not in hosts:
            return JSONResponse({"detail": "forbidden host"}, status_code=403)
        origin = request.headers.get("origin")
        if request.method not in ("GET", "HEAD") and origin and origin not in origins:
            return JSONResponse({"detail": "forbidden origin"}, status_code=403)
        response = await call_next(request)
        # Dashboard files always revalidate (cheap: ETag, 304), so an update to
        # Iris shows up on the next load instead of a stale cached module.
        if not request.url.path.startswith(("/api/", "/ws")) and "cache-control" not in response.headers:
            response.headers["Cache-Control"] = "no-cache"
        return response

    def bind(obj):
        """Replace action specs with ids the page can send back (see core/actions.py)."""
        if isinstance(obj, list):
            return [bind(x) for x in obj]
        if not isinstance(obj, dict):
            return obj
        out = {}
        for k, v in obj.items():
            if k in ("action", "launch") and isinstance(v, dict) and ("argv" in v or "target" in v):
                if "argv" in v and (not v["argv"] or v["argv"][0] is None):
                    out[k] = None
                else:
                    out[k] = {"id": ctx.actions.register({kk: vv for kk, vv in v.items() if kk != "exe"}),
                              "label": v.get("label")}
            else:
                out[k] = bind(v)
        return out

    def range_window(rng: str) -> tuple[float, float, str]:
        now = time.time()
        today = dt.date.today()
        midnight = dt.datetime.combine(today, dt.time()).timestamp()
        if rng == "today":
            return midnight, now, f"today:{today.isoformat()}"
        if rng == "week":
            return now - 7 * 86400, now, f"week:{today.isoformat()}"
        if rng == "session":
            b = notes.block_window(ctx, "current")
            s = b["start"] if b else max(midnight, now - 3 * 3600)
            return s, now, f"block:{int(s)}"
        if rng.startswith("day:"):
            d = dt.date.fromisoformat(rng.split(":", 1)[1])
            s = dt.datetime.combine(d, dt.time()).timestamp()
            return s, min(now, s + 86400), f"day:{d.isoformat()}"
        if rng.startswith("block:"):
            s = float(rng.split(":", 1)[1])
            bl = [b for b in blocks(ctx.store, s - 1, now) if abs(b["start"] - s) < 1]
            e = bl[0]["end"] if bl else min(now, s + 86400)
            return s, e, f"block:{int(s)}"
        raise HTTPException(400, "range must be today, session, week or block:<start>")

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
            "productivity": ctx.productivity_summary,
        }

    @app.websocket("/ws")
    async def ws(sock: WebSocket):
        origin = sock.headers.get("origin")
        if sock.headers.get("host") not in hosts or (origin and origin not in origins):
            await sock.close(code=1008)
            return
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
        keys = {s["app"]: s["exe"] for s in sessions if s.get("exe")}
        return {"date": day.isoformat(), "start": start, "sessions": sessions, "summary": summary, "keys": keys}

    # ---- apps: what did I do in this app? ------------------------------
    @app.get("/api/app")
    async def app_report(label: str, key: str | None = None, range: str = "today"):
        start, end, rkey = range_window(range)
        rep = await asyncio.to_thread(ctx.lenses.report, label, key, start, end)
        rep["note"] = ctx.store.insight(f"app:{label}:{rkey}")
        rep["range"]["key"] = range
        return bind(rep)

    @app.post("/api/app/note")
    async def app_note(body: NoteReq):
        if not body.label:
            raise HTTPException(400, "label required")
        start, end, rkey = range_window(body.range)
        rep = await asyncio.to_thread(ctx.lenses.report, body.label, body.key, start, end)
        if not rep["total"] and not rep["groups"]:
            raise HTTPException(404, "Nothing recorded for this app in that range")
        digest = await asyncio.to_thread(notes.app_digest, ctx, rep)
        ins = await notes.write(ctx, f"app:{body.label}:{rkey}", notes.APP_SYSTEM, digest)
        if ins is None:
            raise HTTPException(503, (ctx.llm.last_error if ctx.llm else None) or "Model busy or unavailable")
        return ins

    # ---- productivity ----------------------------------------------------
    @app.get("/api/productivity")
    async def productivity(range: str = "today"):
        prod = ctx.productivity
        rep = await asyncio.to_thread(prod.report, range, True)
        rep = dict(rep)
        rep["history"] = await asyncio.to_thread(prod.history, 7)
        rep["note"] = ctx.store.insight(f"prod:{rep['range']['key']}")
        return rep

    @app.post("/api/productivity/choice")
    async def productivity_choice(body: Choice):
        try:
            await asyncio.to_thread(ctx.productivity.set_choice, body.key, body.category)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        return {"ok": True}

    @app.post("/api/productivity/note")
    async def productivity_note(body: NoteReq):
        prod = ctx.productivity
        rep = await asyncio.to_thread(prod.report, body.range, True)
        if not rep["total"]:
            raise HTTPException(404, "Nothing recorded in this range yet")
        ins = await notes.write(ctx, f"prod:{rep['range']['key']}", NOTE_SYSTEM, prod.digest(rep))
        if ins is None:
            raise HTTPException(503, (ctx.llm.last_error if ctx.llm else None) or "Model busy or unavailable")
        return ins

    # ---- resume: where was I? ------------------------------------------
    def _resume(which: str) -> dict:
        block = notes.block_window(ctx, which)
        out: dict = {"which": which, "block": None, "note": None, "apps": [], "pickup": []}
        if block:
            out["block"] = {k: block[k] for k in ("start", "end", "active")}
            out["block"]["label"] = notes.describe(block)
            out["apps"] = block["apps"][:8]
            out["note"] = ctx.store.insight(f"recap:{int(block['start'])}")
        start, end = (block["start"], block["end"]) if block else (time.time() - 86400, time.time())
        for lens, spec in ctx.lenses.launchers():
            label = lens.labels[0] if lens.labels else spec["label"]
            rep = ctx.lenses.report(label, lens.exes[0] if lens.exes else None, start, end)
            out["pickup"].append({
                "lens": lens.id, "label": spec["label"], "app": label, "key": lens.exes[0] if lens.exes else None,
                "seconds": rep["total"], "launch": spec, "items": rep["resume"][:3],
            })
        return out

    @app.get("/api/resume")
    async def resume(which: str = "last"):
        return bind(await asyncio.to_thread(_resume, which))

    @app.post("/api/resume/note")
    async def resume_note(body: NoteReq):
        block = await asyncio.to_thread(notes.block_window, ctx, body.which)
        if not block:
            raise HTTPException(404, "No session to recap yet")
        ins = await notes.recap(ctx, block)
        if ins is None:
            raise HTTPException(503, (ctx.llm.last_error if ctx.llm else None) or "Model busy or unavailable")
        return ins

    @app.post("/api/launch")
    async def launch(body: Launch):
        try:
            spec = await asyncio.to_thread(ctx.actions.run, body.id)
        except KeyError:
            raise HTTPException(404, "Unknown or expired action. Refresh and try again.")
        except (OSError, ValueError) as exc:
            raise HTTPException(500, str(exc))
        return {"ok": True, "label": spec.get("label")}

    @app.get("/api/icon/{key}")
    async def icon(key: str):
        key = key.lower()
        path = None
        procs = ctx.collectors.get("procs")
        if procs is not None and key in getattr(procs, "labels", {}):
            path = procs.labels[key][1]
        if not path:
            for lens, spec in ctx.lenses.launchers():
                if key in lens.exes or key == lens.id:
                    path = spec.get("exe")
                    break
        data = await asyncio.to_thread(ctx.icons.png, path or "", 64) if path else None
        if not data:
            return Response(status_code=404)
        return Response(data, media_type="image/png", headers={"Cache-Control": "max-age=86400"})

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
    async def act(body: Act):  # advisor suggestions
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
