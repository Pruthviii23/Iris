"""Foreground application sessions and idle detection.

Records which app is focused and for how long. Window titles are kept
locally (configurable, and redacted for listed apps). No screenshots,
no keystrokes: only "which window had focus, from when to when".
"""

from __future__ import annotations

import time

import psutil

from iris.core import winapi
from iris.core.plugin import Collector, Sample

LOCK_APPS = {"lockapp.exe", "logonui.exe"}


class Activity(Collector):
    id = "activity"
    interval = 1.0
    persist = False
    description = "Focused application, window title and idle time"

    def available(self) -> bool:
        return winapi.IS_WINDOWS

    def setup(self) -> None:
        self.afk_after = float(self.options.get("afk_after_seconds", 180))
        priv = self.ctx.cfg["privacy"]
        self.keep_titles = bool(priv.get("store_window_titles", True))
        self.redact = {a.lower() for a in priv.get("redact_titles_for", [])}
        self.names: dict[int, tuple[float, str, str]] = {}  # pid -> (ctime, exe name, label)
        self.cur: dict | None = None
        self.last_flush = 0.0
        self.switches = 0

    def _app(self, pid: int) -> tuple[str, str]:
        try:
            p = psutil.Process(pid)
            ct = p.create_time()
            cached = self.names.get(pid)
            if cached and cached[0] == ct:
                return cached[1], cached[2]
            name = p.name()
            try:
                label = winapi.file_description(p.exe()) or name
            except Exception:
                label = name
            self.names[pid] = (ct, name, label)
            if len(self.names) > 2000:
                self.names.clear()
            return name, label
        except Exception:
            return "unknown", "Unknown"

    def sample(self) -> Sample:
        now = time.time()
        idle = winapi.idle_seconds()
        fg = winapi.foreground()
        app, label, title = "idle", "Away", ""
        afk = idle >= self.afk_after
        if fg and not afk:
            pid, title = fg
            app, label = self._app(pid)
            if app.lower() in LOCK_APPS:
                afk = True
        if afk:
            app, label, title = "idle", "Away", ""
        if not self.keep_titles or app.lower() in self.redact:
            title = ""
        title = title[:300]

        cur = self.cur
        if cur is None or cur["app"] != app or cur["title"] != title:
            if cur is not None:
                # An idle period is back-dated to when input actually stopped.
                end = now - idle if afk and cur["app"] != "idle" else now
                self._close(cur, max(cur["start"], end))
                if app != cur["app"]:
                    self.switches += 1
            start = now - idle if afk else now
            self.cur = cur = {"app": app, "label": label, "title": title, "start": start, "end": now, "afk": afk,
                              "sid": None, "exe": None if afk else app.lower()}
        cur["end"] = now
        if now - self.last_flush >= 10:
            self._flush(cur)

        return Sample(
            {"activity.idle": round(idle, 1)},
            {
                "app": app, "key": app.lower(), "label": label, "title": title, "since": cur["start"],
                "idle": round(idle, 1), "afk": afk, "switches": self.switches,
            },
        )

    def _flush(self, cur: dict) -> None:
        if cur["end"] - cur["start"] < 1:
            return
        cur["sid"] = self.ctx.store.upsert_session(
            cur["sid"], cur["start"], cur["end"], cur["label"] if cur["app"] != "idle" else "Away",
            cur["title"], cur["afk"], cur["exe"],
        )
        self.last_flush = time.time()

    def _close(self, cur: dict, end: float) -> None:
        cur["end"] = end
        self._flush(cur)
