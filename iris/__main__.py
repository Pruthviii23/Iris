"""python -m iris  [--no-browser] [--port N] [--config path]"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import webbrowser
from pathlib import Path

import uvicorn

from iris import config
from iris.core.runtime import Context, Runtime
from iris.llm import Ollama
from iris.server import create_app


def main() -> None:
    ap = argparse.ArgumentParser(prog="iris")
    ap.add_argument("--config", type=Path)
    ap.add_argument("--port", type=int)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()

    cfg = config.load(args.config)
    if args.port:
        cfg["server"]["port"] = args.port
    url = f"http://{cfg['server']['host']}:{cfg['server']['port']}/"

    # Single instance: if Iris is already running, just open its dashboard.
    try:
        import httpx

        if httpx.get(url + "api/status", timeout=1.5).status_code == 200:
            if not args.no_browser:
                webbrowser.open(url)
            return
    except Exception:
        pass

    log_dir = config.ROOT / "data"
    log_dir.mkdir(exist_ok=True)
    handlers: list[logging.Handler] = [logging.FileHandler(log_dir / "iris.log", encoding="utf-8")]
    if sys.stdout and sys.stdout.isatty():
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)-5s %(name)s: %(message)s", datefmt="%H:%M:%S")

    ctx = Context(cfg)
    if cfg["llm"].get("enabled", True):
        ctx.llm = Ollama(cfg["llm"])
    runtime = Runtime(ctx)
    runtime.load_plugins()
    app = create_app(ctx)

    @app.on_event("startup")
    async def _start():
        if ctx.llm:
            asyncio.create_task(ctx.llm.probe())
        await runtime.start()
        if cfg["server"]["open_browser"] and not args.no_browser:
            webbrowser.open(url)

    @app.on_event("shutdown")
    async def _stop():
        await runtime.stop()

    uvicorn.run(app, host=cfg["server"]["host"], port=cfg["server"]["port"], log_level="warning",
                log_config=None, ws_ping_interval=20)


if __name__ == "__main__":
    main()
