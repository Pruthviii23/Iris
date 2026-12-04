"""Thin async client for a local Ollama server. Nothing here talks to the internet."""

from __future__ import annotations

import json
import logging
import time
from typing import Any, AsyncIterator

import httpx

log = logging.getLogger("iris.llm")


class Ollama:
    def __init__(self, cfg: dict[str, Any]):
        self.host = cfg["host"].rstrip("/")
        self.model = cfg["model"]
        self.ask_model = cfg.get("ask_model") or self.model
        self.keep_alive = cfg.get("keep_alive", "2m")
        self.options = {"num_thread": int(cfg.get("num_thread", 4)), "temperature": 0.3}
        self.reachable = False
        self.models: list[str] = []
        self.busy = False
        self.last_error: str | None = None
        self.last_ms: float | None = None

    def state(self) -> dict[str, Any]:
        return {
            "enabled": True, "reachable": self.reachable, "model": self.model, "ask_model": self.ask_model,
            "busy": self.busy, "last_error": self.last_error, "last_ms": self.last_ms, "models": self.models,
        }

    async def probe(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=3) as c:
                r = await c.get(f"{self.host}/api/tags")
                r.raise_for_status()
                self.models = [m["name"] for m in r.json().get("models", [])]
            self.reachable = True
            if self.model not in self.models and self.models:
                log.warning("model %s not installed; available: %s", self.model, ", ".join(self.models))
        except Exception as exc:
            self.reachable = False
            self.last_error = f"Ollama not reachable at {self.host}"
            log.info("ollama probe failed: %s", exc)
        return self.reachable

    async def chat(self, messages: list[dict], model: str | None = None, fmt: str | dict | None = None) -> str:
        parts = []
        async for chunk in self.stream(messages, model, fmt):
            parts.append(chunk)
        return "".join(parts).strip()

    async def stream(self, messages: list[dict], model: str | None = None,
                     fmt: str | dict | None = None) -> AsyncIterator[str]:
        body = {
            "model": model or self.model, "messages": messages, "stream": True,
            "keep_alive": self.keep_alive, "options": self.options, "think": False,
        }
        if fmt:
            body["format"] = fmt  # "json" or a JSON schema: constrained output
        self.busy = True
        t0 = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=5)) as c:
                async with c.stream("POST", f"{self.host}/api/chat", json=body) as r:
                    if r.status_code >= 400:
                        text = (await r.aread()).decode(errors="replace")
                        raise RuntimeError(f"ollama {r.status_code}: {text[:200]}")
                    async for line in r.aiter_lines():
                        if not line:
                            continue
                        msg = json.loads(line)
                        if msg.get("error"):
                            raise RuntimeError(msg["error"])
                        piece = msg.get("message", {}).get("content", "")
                        if piece:
                            yield piece
            self.reachable = True
            self.last_error = None
        except httpx.ConnectError:
            self.reachable = False
            self.last_error = f"Ollama not reachable at {self.host}"
            raise
        except Exception as exc:
            self.last_error = str(exc)
            raise
        finally:
            self.busy = False
            self.last_ms = round((time.perf_counter() - t0) * 1000)
