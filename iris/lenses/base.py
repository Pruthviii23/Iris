"""Lens: turns an application's raw focus sessions into something meaningful.

The dashboard never knows which app it's looking at. Every lens returns the
same schema, and the UI renders that schema generically:

    {
      "noun": "Sites",                      # what a group is
      "groups": [{                          # ranked, biggest first
          "name": "github.com", "sub": "4 pages", "seconds": 812,
          "action": spec | None,            # click the group
          "items": [{"title": "...", "sub": "14:02", "seconds": 120, "action": spec | None}],
      }],
      "sections": [{                        # anything else worth showing
          "title": "Searches", "style": "chips" | "list",
          "items": [{"title": "...", "sub": "...", "action": spec | None}],
      }],
      "total": 1234,                        # optional override of focus time
    }

An action `spec` is registered server-side and only its id reaches the page
(see iris/core/actions.py).

Adding a lens: subclass Lens in a new module under iris/lenses/. Set `exes`
(lower-case executable names) and override `parse` for title-only apps, or
`build` when the app has richer local data (browser history, logs).
"""

from __future__ import annotations

import re
import time
from collections import defaultdict
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from iris.core.runtime import Context


def hhmm(ts: float) -> str:
    return time.strftime("%H:%M", time.localtime(ts))


def dur(s: float) -> str:
    s = int(s)
    if s < 60:
        return f"{s}s"
    h, m = divmod(s // 60, 60)
    return f"{h}h {m:02d}m" if h else f"{m}m"


class Lens:
    id: str = ""
    noun: str = "Windows"
    exes: tuple[str, ...] = ()
    labels: tuple[str, ...] = ()
    #: lower runs first when several lenses match
    priority: int = 100

    def __init__(self, ctx: "Context"):
        self.ctx = ctx

    # ---- matching ------------------------------------------------------
    def matches(self, key: str | None, label: str | None) -> bool:
        return (key or "").lower() in self.exes or (label or "") in self.labels

    def available(self) -> bool:
        return True

    # ---- reading -------------------------------------------------------
    def parse(self, title: str, label: str) -> tuple[str, str | None]:
        """(group, item) from one window title. Default: the title, minus the app's own suffix."""
        t = title.strip()
        if " - " in t:
            head, tail = t.rsplit(" - ", 1)
            words = [w for w in (label or "").lower().split() if len(w) > 3]
            if tail.lower() in (label or "").lower() or any(w in tail.lower() for w in words):
                t = head  # "Monitoring - File Explorer" -> "Monitoring"
        return (t or "Untitled", None)

    def build(self, rows: list[dict], start: float, end: float, label: str) -> dict[str, Any]:
        """Group clipped focus rows ({title, start, end, seconds}) via `parse`."""
        groups: dict[str, dict] = {}
        for r in rows:
            g, item = self.parse(r["title"], label)
            grp = groups.setdefault(g, {"name": g, "seconds": 0.0, "last": 0.0, "items": defaultdict(lambda: [0.0, 0.0])})
            grp["seconds"] += r["seconds"]
            grp["last"] = max(grp["last"], r["end"])
            if item:
                it = grp["items"][item]
                it[0] += r["seconds"]
                it[1] = max(it[1], r["end"])
        out = []
        for g in groups.values():
            items = sorted(g["items"].items(), key=lambda kv: kv[1][0], reverse=True)
            out.append({
                "name": g["name"], "seconds": round(g["seconds"]), "sub": f"last {hhmm(g['last'])}",
                "items": [{"title": k, "seconds": round(v[0]), "sub": hhmm(v[1])} for k, v in items[:25]],
            })
        out.sort(key=lambda g: g["seconds"], reverse=True)
        return {"noun": self.noun, "groups": out[:40], "sections": []}

    # ---- what each moment was about (used by productivity) -------------
    def subjects(self, rows: list[dict], start: float, end: float, label: str) -> list[dict[str, Any]]:
        """For each row, what it was about: {"kind": "app"|"site", "subject": str, "detail": str}.

        `subject` is what gets classified (an exe, a site); `detail` is the page or
        file, shown in breakdowns and used for title rules. Default: the app itself."""
        key = (rows[0].get("exe") if rows else None) or label
        return [{"kind": "app", "subject": (r.get("exe") or key or label).lower(),
                 "detail": self.parse(r["title"], label)[0]} for r in rows]

    # ---- picking up ----------------------------------------------------
    def launcher(self) -> dict[str, Any] | None:
        """{label, exe, argv} to open the app itself, or None."""
        return None

    def resume(self, report: dict[str, Any], start: float, end: float) -> list[dict[str, Any]]:
        """Up to a few 'pick up where you left off' items: {title, sub, action}."""
        return []

    # ---- for the model -------------------------------------------------
    def digest(self, report: dict[str, Any]) -> str:
        parts = []
        for g in report["groups"][:5]:
            items = ", ".join(i["title"][:60] for i in g["items"][:3])
            parts.append(f"{g['name'][:70]} {dur(g['seconds'])}" + (f" ({items})" if items else ""))
        out = "; ".join(parts)
        for s in report.get("sections", [])[:2]:
            out += f". {s['title']}: " + ", ".join(i["title"][:50] for i in s["items"][:6])
        return out


class Generic(Lens):
    """Fallback for any app without a dedicated lens: groups by window title."""

    id = "generic"
    priority = 1000

    def matches(self, key, label) -> bool:
        return True


SPACES = re.compile(r"\s+")
