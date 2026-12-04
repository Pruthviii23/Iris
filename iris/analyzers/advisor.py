"""Housekeeping suggestions. The advisor only ever *suggests* and opens the
relevant folder or Settings page; it never deletes or changes anything itself."""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path

import psutil

from iris.core import winapi
from iris.core.plugin import Analyzer

GB = 2**30


def _scan(root: Path, older_than_days: float, budget_s: float = 8.0, max_files: int = 300_000) -> dict:
    """Total size and size of files older than N days, within a time budget."""
    cutoff = time.time() - older_than_days * 86400
    total = old = files = 0
    t0 = time.monotonic()
    stack = [str(root)]
    partial = False
    while stack:
        if time.monotonic() - t0 > budget_s or files > max_files:
            partial = True
            break
        path = stack.pop()
        try:
            with os.scandir(path) as it:
                for e in it:
                    try:
                        if e.is_symlink():
                            continue
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                        else:
                            st = e.stat(follow_symlinks=False)
                            files += 1
                            total += st.st_size
                            if st.st_mtime < cutoff:
                                old += st.st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return {"total": total, "old": old, "files": files, "partial": partial}


def _startup_entries() -> list[str]:
    names: list[str] = []
    try:
        import winreg

        for hive, path in (
            (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run"),
            (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Run"),
            (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run"),
        ):
            try:
                with winreg.OpenKey(hive, path) as k:
                    i = 0
                    while True:
                        try:
                            names.append(winreg.EnumValue(k, i)[0])
                            i += 1
                        except OSError:
                            break
            except OSError:
                continue
    except ImportError:
        return names
    for folder in (
        Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs\Startup",
        Path(os.environ.get("PROGRAMDATA", "")) / r"Microsoft\Windows\Start Menu\Programs\StartUp",
    ):
        try:
            names += [p.stem for p in folder.iterdir() if p.suffix.lower() in (".lnk", ".url", ".exe", ".bat")]
        except OSError:
            pass
    # "MicrosoftEdgeAutoLaunch_4AEAC05F..." -> "MicrosoftEdgeAutoLaunch"
    import re

    clean = {re.sub(r"[_-]?[0-9A-F]{16,}$", "", n) or n for n in names}
    return sorted(clean, key=str.lower)


def _gb(b: float) -> str:
    return f"{b / GB:.1f} GB"


class Advisor(Analyzer):
    id = "advisor"
    interval = 1800.0
    description = "Cleanup and housekeeping suggestions (never acts on its own)"

    async def start(self) -> None:
        await asyncio.sleep(float(self.options.get("first_run_delay", 20)))

    async def run(self) -> None:
        items = await asyncio.to_thread(self._file_checks)
        items += self._live_checks()
        self.ctx.set_suggestions(self.id, items)

    # ---- slow, filesystem-bound -----------------------------------------
    def _file_checks(self) -> list[dict]:
        out: list[dict] = []
        temp_dirs = [Path(os.environ.get("TEMP", "")), Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Temp"]
        temp_total = temp_old = 0
        for d in temp_dirs:
            if d.exists():
                r = _scan(d, 7)
                temp_total += r["total"]
                temp_old += r["old"]
        if temp_old > 1 * GB:
            out.append({
                "id": "temp", "severity": "info", "bytes": temp_old,
                "title": f"{_gb(temp_old)} of temporary files are over a week old",
                "detail": f"Temp folders hold {_gb(temp_total)} in total. Storage Sense or Disk Cleanup can clear them safely.",
                "actions": [
                    {"label": "Storage settings", "target": "ms-settings:storagesense"},
                    {"label": "Open Temp", "target": str(temp_dirs[0])},
                ],
            })

        downloads = Path.home() / "Downloads"
        if downloads.exists():
            r = _scan(downloads, 90)
            if r["old"] > 2 * GB:
                out.append({
                    "id": "downloads", "severity": "info", "bytes": r["old"],
                    "title": f"{_gb(r['old'])} in Downloads untouched for 90 days",
                    "detail": f"Downloads holds {_gb(r['total'])} across {r['files']:,} files. Old installers and archives are usually safe to remove.",
                    "actions": [{"label": "Open Downloads", "target": str(downloads)}],
                })

        rb = winapi.recycle_bin()
        if rb and rb[0] > 1 * GB:
            out.append({
                "id": "recycle", "severity": "info", "bytes": rb[0],
                "title": f"Recycle Bin is holding {_gb(rb[0])}",
                "detail": f"{rb[1]:,} items. Emptying it returns the space to the drive.",
                "actions": [{"label": "Open Recycle Bin", "target": "shell:RecycleBinFolder"}],
            })

        startup = _startup_entries()
        limit = int(self.options.get("startup_limit", 8))
        if len(startup) > limit:
            out.append({
                "id": "startup", "severity": "info",
                "title": f"{len(startup)} apps launch at sign-in",
                "detail": "Each one adds to boot time and idles in the background: " + ", ".join(startup[:12]) + ("..." if len(startup) > 12 else ""),
                "actions": [{"label": "Startup apps", "target": "ms-settings:startupapps"}],
            })
        return out

    # ---- cheap, from live state -----------------------------------------
    def _live_checks(self) -> list[dict]:
        out: list[dict] = []
        uptime = time.time() - psutil.boot_time()
        if uptime > 7 * 86400:
            out.append({
                "id": "uptime", "severity": "info",
                "title": f"Up for {uptime / 86400:.0f} days without a restart",
                "detail": "Pending updates, leaked handles and driver state accumulate. A restart clears them.",
                "actions": [{"label": "Windows Update", "target": "ms-settings:windowsupdate"}],
            })

        vols = self.ctx.bus.latest.get("volumes")
        for v in (vols or {}).get("d") or []:
            if v["pct"] >= 85:
                out.append({
                    "id": f"vol:{v['mount']}", "severity": "warn" if v["pct"] >= 92 else "info", "bytes": v["free"],
                    "title": f"Drive {v['mount']} has {_gb(v['free'])} left",
                    "detail": f"{v['pct']:.0f}% used. Below about 10% free, Windows updates and paging start to suffer.",
                    "actions": [{"label": "Storage settings", "target": "ms-settings:storagesense"}],
                })

        procs = self.ctx.collectors.get("procs")
        fg = (self.ctx.bus.latest.get("activity") or {}).get("d") or {}
        if procs is not None:
            for r in procs.consumers(60, top=6):
                if r["cpu_avg"] >= 4 and r["app"] != fg.get("label"):
                    out.append({
                        "id": f"drain:{r['exe']}", "severity": "info",
                        "title": f"{r['app']} averaged {r['cpu_avg']:.1f}% CPU over the last hour",
                        "detail": "Steady background load. If you weren't using it, it may be worth closing or checking its settings.",
                        "actions": [],
                    })
                if r["mem_peak"] >= 4 * GB:
                    out.append({
                        "id": f"mem:{r['exe']}", "severity": "info", "bytes": r["mem_peak"],
                        "title": f"{r['app']} peaked at {_gb(r['mem_peak'])} of memory",
                        "detail": "Restarting long-running apps returns memory they have accumulated.",
                        "actions": [],
                    })
        return out
