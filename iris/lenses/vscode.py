"""VS Code: projects and the files you had open, from "file - project - Visual Studio Code".
Pick-up reopens folders from VS Code's own recent list."""

from __future__ import annotations

import json
import os
import re
import sqlite3
from pathlib import Path
from urllib.parse import unquote, urlparse

from .base import Lens, dur

LOCAL = Path(os.environ.get("LOCALAPPDATA", ""))
APPDATA = Path(os.environ.get("APPDATA", ""))
SUFFIX = re.compile(r"\s-\s(?:Visual Studio Code|VS Code)(?:\s.*)?$")


def _uri_path(uri: str) -> str | None:
    u = urlparse(uri)
    if u.scheme != "file":
        return None
    p = unquote(u.path)
    if re.match(r"^/[A-Za-z]:", p):
        p = p[1:]
    return str(Path(p))


class VSCode(Lens):
    id = "vscode"
    noun = "Projects"
    exes = ("code.exe",)
    labels = ("Visual Studio Code",)
    priority = 10
    state = APPDATA / "Code" / "User" / "globalStorage" / "state.vscdb"
    exe_paths = (LOCAL / "Programs/Microsoft VS Code/Code.exe",
                 Path(os.environ.get("ProgramFiles", "")) / "Microsoft VS Code/Code.exe")

    @property
    def exe(self) -> str | None:
        return next((str(p) for p in self.exe_paths if p.exists()), None)

    def available(self) -> bool:
        return self.exe is not None

    def launcher(self):
        return {"label": "VS Code", "exe": self.exe, "argv": [self.exe]}

    def parse(self, title, label):
        t = SUFFIX.sub("", title).strip().lstrip("●• ").strip()
        t = re.sub(r"\s\((?:Workspace|Remote.*?)\)$", "", t)
        parts = t.split(" - ")
        if len(parts) >= 2:
            return parts[-1].strip(), " - ".join(parts[:-1]).strip()
        return (parts[0] or "VS Code"), None

    def recent(self) -> list[str]:
        """Folders VS Code knows about, most relevant first: the last active and open
        windows (storage.json), then its recently-opened list (state.vscdb, older builds),
        then folders it has associated with a profile."""
        uris: list[str] = []
        storage = self.state.parent / "storage.json"
        try:
            data = json.loads(storage.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        ws = data.get("windowsState") or {}
        for w in [ws.get("lastActiveWindow") or {}, *(ws.get("openedWindows") or [])]:
            if w.get("folder"):
                uris.append(w["folder"])
        uris += [f.get("folderUri") for f in (data.get("backupWorkspaces") or {}).get("folders", [])]
        if self.state.exists():
            try:
                con = sqlite3.connect(f"file:{self.state}?mode=ro&immutable=1", uri=True)
                try:
                    row = con.execute("SELECT value FROM ItemTable WHERE key = 'history.recentlyOpenedPathsList'").fetchone()
                finally:
                    con.close()
                for e in json.loads(row[0]).get("entries", []) if row else []:
                    uris.append(e.get("folderUri") or (e.get("workspace") or {}).get("configPath"))
            except (sqlite3.Error, json.JSONDecodeError):
                pass
        uris += list(((data.get("profileAssociations") or {}).get("workspaces") or {}).keys())
        out: list[str] = []
        for uri in uris:
            p = _uri_path(uri) if uri else None
            if p and os.path.isdir(p) and p not in out:
                out.append(p)
        return out

    def build(self, rows, start, end, label):
        out = super().build(rows, start, end, label)
        recent = {Path(p).name.casefold(): p for p in reversed(self.recent())}  # newest wins
        for g in out["groups"]:
            path = recent.get(g["name"].casefold())
            if path:
                g["action"] = {"label": f"Open {g['name']}", "argv": [self.exe, path]}
                g["sub"] = f"{path}"
            g["items"] = [i for i in g["items"] if i["title"] not in ("Welcome",)] or g["items"]
        return out

    def resume(self, report, start, end):
        seen = [g for g in report["groups"] if g.get("action")]
        items = [{"title": g["name"], "sub": f"{dur(g['seconds'])} last session", "action": g["action"]} for g in seen[:3]]
        if len(items) < 3:
            used = {i["title"].casefold() for i in items}
            for p in self.recent():
                if Path(p).name.casefold() not in used:
                    items.append({"title": Path(p).name, "sub": "recent", "action": {"label": Path(p).name, "argv": [self.exe, p]}})
                    used.add(Path(p).name.casefold())
                if len(items) >= 3:
                    break
        return items

    def digest(self, report):
        return "Projects: " + "; ".join(
            f"{g['name']} {dur(g['seconds'])}" + (" (files: " + ", ".join(i["title"] for i in g["items"][:5]) + ")" if g["items"] else "")
            for g in report["groups"][:5])
