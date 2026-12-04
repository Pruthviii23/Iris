"""Claude Code: which projects you worked on and what you asked, from Claude Code's
own local session logs (~/.claude/projects/*/*.jsonl). Read-only.

Claude Code lives inside a terminal or an editor, so window focus can't see it;
its logs can. Pick-up opens Windows Terminal in the project with `claude --continue`.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import threading
from pathlib import Path

from .base import Lens, dur, hhmm

HOME = Path.home()
ACTIVE_GAP = 300  # gaps between messages longer than this don't count as active time


def _ts(s: str) -> float | None:
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except (ValueError, AttributeError):
        return None


def _prompt(msg: dict) -> str | None:
    """The text a person typed, or None for tool results, commands and meta lines."""
    if msg.get("type") != "user" or msg.get("isMeta") or msg.get("isSidechain"):
        return None
    content = (msg.get("message") or {}).get("content")
    if isinstance(content, list):
        texts = [c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"]
        if not texts:
            return None
        content = " ".join(texts)
    if not isinstance(content, str):
        return None
    text = " ".join(content.split())
    if not text or text.startswith(("<", "Caveat:", "[Request interrupted", "This session is being continued")):
        return None
    return text


class ClaudeCode(Lens):
    id = "claude_code"
    noun = "Projects"
    exes = ("claude.exe",)
    labels = ("Claude Code", "Claude")
    priority = 10
    root = HOME / ".claude" / "projects"

    def __init__(self, ctx):
        super().__init__(ctx)
        self._cache: dict[str, tuple[float, list]] = {}
        self._lock = threading.Lock()

    def available(self) -> bool:
        return self.root.exists()

    @property
    def claude(self) -> str:
        exe = Path(os.environ.get("APPDATA", "")) / "npm/node_modules/@anthropic-ai/claude-code/bin/claude.exe"
        return str(exe) if exe.exists() else (shutil.which("claude") or "claude")

    def _terminal(self, cwd: str, *args: str) -> dict:
        wt = shutil.which("wt")
        argv = [wt, "-d", cwd, self.claude, *args] if wt else ["cmd.exe", "/c", "start", "cmd", "/k", self.claude, *args]
        return {"argv": argv, "cwd": cwd}

    def _latest_cwd(self) -> str:
        """Working directory of the most recently written transcript (reads a few lines only)."""
        try:
            newest = max((f for d in self.root.iterdir() if d.is_dir() for f in d.glob("*.jsonl")),
                         key=lambda f: f.stat().st_mtime, default=None)
            if newest:
                with newest.open(encoding="utf-8", errors="replace") as fh:
                    for _, line in zip(range(200), fh):
                        if '"cwd"' in line:
                            cwd = json.loads(line).get("cwd")
                            if cwd and os.path.isdir(cwd):
                                return cwd
        except (OSError, json.JSONDecodeError):
            pass
        return str(HOME)

    def launcher(self):
        spec = self._terminal(self._latest_cwd())
        spec["label"] = "Claude Code"
        spec["exe"] = self.claude
        return spec

    # ---- logs ----------------------------------------------------------
    def _events(self, f: Path) -> list:
        """[(ts, cwd, prompt|None)] for one transcript, cached by mtime."""
        key = str(f)
        mtime = f.stat().st_mtime
        with self._lock:
            hit = self._cache.get(key)
            if hit and hit[0] == mtime:
                return hit[1]
        events = []
        try:
            with f.open(encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if '"timestamp"' not in line:
                        continue
                    try:
                        msg = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    t = _ts(msg.get("timestamp"))
                    if t is not None:
                        events.append((t, msg.get("cwd"), _prompt(msg)))
        except OSError:
            return []
        with self._lock:
            self._cache[key] = (mtime, events)
        return events

    def _sessions(self, start: float, end: float) -> list[dict]:
        out = []
        try:
            files = [f for d in self.root.iterdir() if d.is_dir() for f in d.glob("*.jsonl")]
        except OSError:
            return out
        for f in files:
            try:
                if f.stat().st_mtime < start:
                    continue
            except OSError:
                continue
            ev = [e for e in self._events(f) if start <= e[0] <= end]
            if not ev:
                continue
            cwd = next((e[1] for e in reversed(ev) if e[1]), None) or next((e[1] for e in self._events(f) if e[1]), None)
            active = sum(min(b[0] - a[0], ACTIVE_GAP) for a, b in zip(ev, ev[1:]))
            prompts = [(e[0], e[2]) for e in ev if e[2]]
            out.append({"cwd": cwd or str(HOME), "start": ev[0][0], "end": ev[-1][0], "active": active, "prompts": prompts})
        out.sort(key=lambda s: s["end"], reverse=True)
        return out

    def _projects(self, start: float, end: float) -> list[dict]:
        projects: dict[str, dict] = {}
        for s in self._sessions(start, end):
            p = projects.setdefault(s["cwd"], {"cwd": s["cwd"], "seconds": 0.0, "last": 0.0, "sessions": []})
            p["seconds"] += s["active"]
            p["last"] = max(p["last"], s["end"])
            p["sessions"].append(s)
        return sorted(projects.values(), key=lambda p: p["last"], reverse=True)

    # ---- report --------------------------------------------------------
    def build(self, rows, start, end, label):
        projects = self._projects(start, end)
        groups = []
        for p in sorted(projects, key=lambda p: p["seconds"], reverse=True):
            name = Path(p["cwd"]).name or p["cwd"]
            cont = self._terminal(p["cwd"], "--continue")
            cont["label"] = f"Continue in {name}"
            groups.append({
                "name": name, "seconds": round(p["seconds"]),
                "sub": f"{len(p['sessions'])} session{'s' if len(p['sessions']) != 1 else ''}, last {hhmm(p['last'])}",
                "action": cont,
                "items": [{
                    "title": (s["prompts"][0][1][:120] if s["prompts"] else "(no prompts)"),
                    "sub": f"{len(s['prompts'])} prompts, {hhmm(s['start'])} to {hhmm(s['end'])}",
                    "seconds": round(s["active"]),
                } for s in p["sessions"][:12]],
            })
        recent = sorted(((t, txt) for p in projects for s in p["sessions"] for t, txt in s["prompts"]), reverse=True)
        sections = [{"title": "Recent prompts", "style": "list",
                     "items": [{"title": txt[:160], "sub": hhmm(t)} for t, txt in recent[:10]]}] if recent else []
        spans = [[s["start"], s["end"]] for p in projects for s in p["sessions"]]
        return {"noun": self.noun, "groups": groups, "sections": sections,
                "total": sum(g["seconds"] for g in groups), "spans": sorted(spans)}

    def resume(self, report, start, end):
        return [{"title": g["name"], "sub": f"continue, {g['sub']}", "action": g["action"]} for g in report["groups"][:3]]

    def digest(self, report):
        out = []
        for g in report["groups"][:4]:
            asks = "; ".join(i["title"][:90] for i in g["items"][:3])
            out.append(f"project {g['name']} {dur(g['seconds'])} (asked: {asks})")
        return "Claude Code: " + ", ".join(out)
