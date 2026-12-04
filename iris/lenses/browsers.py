"""Chromium browsers (Brave, Chrome, Edge): which sites had your attention, and for how long.

Focus time comes from Iris' own window-title sessions ("<page title> - Brave").
Each page title is matched to a URL in the browser's local History database
(read from a private copy, never modified) to find the site. History also
gives what happened there: searches, videos watched, sites opened in passing.
Incognito/private windows are not in History and show as page titles only.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .base import Lens, dur, hhmm

log = logging.getLogger("iris.lenses.browsers")

EPOCH_DELTA = 11644473600  # seconds between 1601-01-01 and 1970-01-01
LOCAL = Path(os.environ.get("LOCALAPPDATA", ""))
PF = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
PF86 = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
SKIP_PROFILES = {"Guest Profile", "System Profile"}
COUNT_PREFIX = re.compile(r"^\(\d+\+?\)\s*")

SEARCH = [  # (host contains, path startswith, query param, engine label)
    ("google.", "/search", "q", "Google"),
    ("bing.com", "/search", "q", "Bing"),
    ("duckduckgo.com", "/", "q", "DuckDuckGo"),
    ("youtube.com", "/results", "search_query", "YouTube"),
    ("github.com", "/search", "q", "GitHub"),
    ("x.com", "/search", "q", "X"),
    ("reddit.com", "/search", "q", "Reddit"),
    ("perplexity.ai", "/search", "q", "Perplexity"),
]


def _site(url: str) -> str:
    try:
        u = urlparse(url)
    except ValueError:
        return "Other"
    if u.scheme == "file":
        return "Local files"
    if u.scheme not in ("http", "https"):
        return "Browser pages"
    host = (u.hostname or "").removeprefix("www.")
    if host in ("127.0.0.1", "localhost", "[::1]"):
        return f"localhost:{u.port}" if u.port else "localhost"
    return host or "Other"


def _norm(title: str) -> str:
    return COUNT_PREFIX.sub("", title or "").strip().casefold()


class _HistoryCache:
    """Private copies of each profile's History DB, refreshed at most once a minute."""

    def __init__(self, folder: Path):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        self._stamp: dict[str, float] = {}
        self._lock = threading.Lock()

    def copy(self, browser: str, profile: Path) -> Path | None:
        src = profile / "History"
        dst = self.folder / f"{browser}-{profile.name.replace(' ', '_')}.db"
        with self._lock:
            fresh = time.time() - self._stamp.get(str(dst), 0) < 60
            if dst.exists() and fresh:
                return dst
            try:
                shutil.copyfile(src, dst)
                self._stamp[str(dst)] = time.time()
            except OSError as exc:
                log.debug("history copy failed for %s: %s", src, exc)
                if not dst.exists():
                    return None
        return dst


class Chromium(Lens):
    """Base for Chromium browsers. Subclasses only fill in where things live."""

    noun = "Sites"
    priority = 10
    suffix: re.Pattern = re.compile(r"$^")
    data_dir: Path = Path()
    exe_paths: tuple[Path, ...] = ()
    _cache: _HistoryCache | None = None

    def available(self) -> bool:
        return self.data_dir.exists()

    @property
    def exe(self) -> str | None:
        return next((str(p) for p in self.exe_paths if p.exists()), None)

    def launcher(self):
        exe = self.exe
        return {"label": self.labels[0], "exe": exe, "argv": [exe]} if exe else None

    # ---- history -------------------------------------------------------
    def _profiles(self) -> list[Path]:
        try:
            return [p for p in self.data_dir.iterdir()
                    if p.is_dir() and p.name not in SKIP_PROFILES and (p / "History").exists()]
        except OSError:
            return []

    def visits(self, start: float, end: float) -> list[tuple[float, str, str]]:
        """(unix time, url, title) for every visit in range, across profiles."""
        if Chromium._cache is None:
            Chromium._cache = _HistoryCache(Path(self.ctx.store.path).parent / "cache" / "history")
        lo = int((start + EPOCH_DELTA) * 1e6)
        hi = int((end + EPOCH_DELTA) * 1e6)
        out: list[tuple[float, str, str]] = []
        for prof in self._profiles():
            db = Chromium._cache.copy(self.id, prof)
            if db is None:
                continue
            try:
                con = sqlite3.connect(f"file:{db}?mode=ro&immutable=1", uri=True)
                try:
                    rows = con.execute(
                        "SELECT v.visit_time, u.url, u.title FROM visits v JOIN urls u ON u.id = v.url "
                        "WHERE v.visit_time BETWEEN ? AND ? ORDER BY v.visit_time", (lo, hi)).fetchall()
                finally:
                    con.close()
            except sqlite3.Error as exc:
                log.debug("history read failed for %s: %s", db, exc)
                continue
            out += [(t / 1e6 - EPOCH_DELTA, url, title or "") for t, url, title in rows]
        out.sort()
        return out

    # ---- report --------------------------------------------------------
    def page_title(self, title: str) -> str:
        return self.suffix.sub("", title).strip()

    def subjects(self, rows, start, end, label):
        url_for = self._resolver(self.visits(start - 3600, end))
        out = []
        for r in rows:
            page = self.page_title(r["title"]) or "New tab"
            url = url_for(page, r["end"])
            out.append({"kind": "site", "subject": _site(url) if url else "unmatched tab", "detail": page})
        return out

    @staticmethod
    def _resolver(visits):
        """page title + time -> the URL it most likely was, from History."""
        by_title: dict[str, list[tuple[float, str]]] = {}
        for t, url, title in visits:
            by_title.setdefault(_norm(title), []).append((t, url))

        def url_for(page: str, at: float) -> str | None:
            cands = by_title.get(_norm(page))
            if not cands:
                n = _norm(page)
                if len(n) >= 12:  # titles that changed after load ("Inbox (3)")
                    for k, v in by_title.items():
                        if k.startswith(n) or n.startswith(k) and len(k) >= 12:
                            cands = v
                            break
            if not cands:
                return None
            before = [c for c in cands if c[0] <= at + 5]
            return (before[-1] if before else cands[0])[1]

        return url_for

    def build(self, rows, start, end, label):
        visits = self.visits(start - 3600, end)
        url_for = self._resolver(visits)
        sites: dict[str, dict] = {}
        for r in rows:
            page = self.page_title(r["title"]) or "New tab"
            url = url_for(page, r["end"])
            site = _site(url) if url else "Unmatched tabs"
            s = sites.setdefault(site, {"seconds": 0.0, "last": 0.0, "pages": {}})
            s["seconds"] += r["seconds"]
            s["last"] = max(s["last"], r["end"])
            p = s["pages"].setdefault(page, {"seconds": 0.0, "last": 0.0, "url": url})
            p["seconds"] += r["seconds"]
            p["last"] = max(p["last"], r["end"])
            p["url"] = p["url"] or url

        exe = self.exe
        groups = []
        for name, s in sites.items():
            pages = sorted(s["pages"].items(), key=lambda kv: kv[1]["seconds"], reverse=True)
            groups.append({
                "name": name, "seconds": round(s["seconds"]),
                "sub": f"{len(pages)} page{'s' if len(pages) != 1 else ''}, last {hhmm(s['last'])}",
                "items": [{
                    "title": title, "seconds": round(p["seconds"]), "sub": hhmm(p["last"]),
                    "url": p["url"],
                    "action": self._open(p["url"], title) if p["url"] and exe else None,
                } for title, p in pages[:25]],
            })
        groups.sort(key=lambda g: g["seconds"], reverse=True)

        in_range = [v for v in visits if start <= v[0] <= end]
        sections = []
        searches = self._searches(in_range)
        if searches:
            sections.append({"title": "Searches", "style": "chips", "items": searches})
        watched = self._watched(in_range)
        if watched:
            sections.append({"title": "Watched", "style": "list", "items": watched})
        focused = set(sites)
        passing: dict[str, int] = {}
        for _, url, _t in in_range:
            s = _site(url)
            if s not in focused and s not in ("Browser pages", "Other"):
                passing[s] = passing.get(s, 0) + 1
        if passing:
            sections.append({"title": "Also opened", "style": "chips", "items": [
                {"title": s, "sub": f"{n} visit{'s' if n > 1 else ''}"}
                for s, n in sorted(passing.items(), key=lambda kv: kv[1], reverse=True)[:16]]})
        return {"noun": self.noun, "groups": groups[:40], "sections": sections, "visits": len(in_range)}

    def _open(self, url: str, title: str) -> dict[str, Any]:
        return {"label": title[:80], "argv": [self.exe, url], "kind": "url"}

    def _searches(self, visits) -> list[dict]:
        seen: dict[str, dict] = {}
        for t, url, _ in visits:
            try:
                u = urlparse(url)
            except ValueError:
                continue
            host = u.hostname or ""
            for frag, path, param, engine in SEARCH:
                if frag in host and u.path.startswith(path):
                    q = parse_qs(u.query).get(param, [""])[0].strip()
                    if q:
                        seen[q.casefold()] = {"title": q, "sub": f"{engine}, {hhmm(t)}",
                                              "action": self._open(url, q) if self.exe else None}
                    break
        return list(seen.values())[::-1][:14]

    def _watched(self, visits) -> list[dict]:
        seen: dict[str, dict] = {}
        for t, url, title in visits:
            if "youtube.com/watch" in url and title:
                name = re.sub(r"\s-\sYouTube$", "", COUNT_PREFIX.sub("", title))
                seen[name] = {"title": name, "sub": hhmm(t), "action": self._open(url, name) if self.exe else None}
        return list(seen.values())[::-1][:10]

    def resume(self, report, start, end):
        pages = [i for g in report["groups"] if g["name"] != "Unmatched tabs" for i in g["items"] if i.get("action")]
        pages.sort(key=lambda i: i["seconds"], reverse=True)
        seen: set[str] = set()
        pages = [p for p in pages if not (p["title"] in seen or seen.add(p["title"]))]
        return [{"title": p["title"], "sub": f"{_site(p['url'])}  {dur(p['seconds'])}", "action": p["action"]}
                for p in pages[:4]]

    def digest(self, report):
        parts = [f"{g['name']} {dur(g['seconds'])} (" + "; ".join(i["title"][:60] for i in g["items"][:3]) + ")"
                 for g in report["groups"][:6]]
        out = "Sites: " + ", ".join(parts)
        for s in report["sections"]:
            if s["title"] in ("Searches", "Watched"):
                out += f". {s['title']}: " + "; ".join(i["title"][:60] for i in s["items"][:6])
        return out


class Brave(Chromium):
    id = "brave"
    exes = ("brave.exe",)
    labels = ("Brave Browser", "Brave")
    suffix = re.compile(r"\s-\s(?:[^-]+\s-\s)?Brave$")
    data_dir = LOCAL / "BraveSoftware" / "Brave-Browser" / "User Data"
    exe_paths = (LOCAL / "BraveSoftware/Brave-Browser/Application/brave.exe",
                 PF / "BraveSoftware/Brave-Browser/Application/brave.exe",
                 PF86 / "BraveSoftware/Brave-Browser/Application/brave.exe")


class Chrome(Chromium):
    id = "chrome"
    exes = ("chrome.exe",)
    labels = ("Google Chrome",)
    suffix = re.compile(r"\s-\sGoogle Chrome(?:\s-\s.*)?$")
    data_dir = LOCAL / "Google" / "Chrome" / "User Data"
    exe_paths = (PF / "Google/Chrome/Application/chrome.exe", PF86 / "Google/Chrome/Application/chrome.exe",
                 LOCAL / "Google/Chrome/Application/chrome.exe")


class Edge(Chromium):
    id = "edge"
    exes = ("msedge.exe",)
    labels = ("Microsoft Edge",)
    suffix = re.compile(r"\s(?:and \d+ more pages?\s)?-\s(?:.*\s-\s)?Microsoft\u200b?\s?Edge$")
    data_dir = LOCAL / "Microsoft" / "Edge" / "User Data"
    exe_paths = (PF86 / "Microsoft/Edge/Application/msedge.exe", PF / "Microsoft/Edge/Application/msedge.exe")

    def launcher(self):
        return None  # present on every PC; only shown in the launcher bar if configured
