"""Iris as a desktop app: a native window (Edge WebView2) around the dashboard.

    pythonw -m iris.desktop            open the window (starts the runner if needed)
    pythonw -m iris.desktop --delay 30 wait 30 s first (used at sign-in)

The runner (collectors, history, model) is a separate background process, so
closing the window never stops monitoring. Opening Iris again while the window
is up just brings it to the front.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

import httpx

from iris import config

APP_ID = "Iris.Desktop"
TITLE = "Iris"
ICON = Path(__file__).parent / "assets" / "iris.ico"
BG = "#0F1115"  # --bg-0, so the window never flashes white while loading

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
dwm = ctypes.WinDLL("dwmapi")
user32.FindWindowW.restype = wintypes.HWND
user32.LoadImageW.restype = wintypes.HANDLE
user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
kernel32.CreateMutexW.restype = wintypes.HANDLE
EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def runner_up(url: str) -> bool:
    try:
        return httpx.get(url + "api/status", timeout=1.5).status_code == 200
    except httpx.HTTPError:
        return False


def ensure_runner(url: str) -> bool:
    if runner_up(url):
        return True
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    subprocess.Popen([str(pyw if pyw.exists() else exe), "-m", "iris", "--no-browser"], cwd=config.ROOT,
                     creationflags=0x00000008 | 0x08000000, close_fds=True)  # detached, no console
    for _ in range(60):
        time.sleep(0.5)
        if runner_up(url):
            return True
    return False


def own_window() -> int | None:
    """The top-level window titled 'Iris' that belongs to this process."""
    found: list[int] = []
    me = os.getpid()

    def cb(hwnd, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == me and user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(64)
            user32.GetWindowTextW(hwnd, buf, 64)
            if buf.value == TITLE:
                found.append(hwnd)
                return False
        return True

    user32.EnumWindows(EnumProc(cb), 0)
    return found[0] if found else None


def style_window(hwnd: int) -> None:
    """Dark title bar in Iris' own colour, and the Iris icon (taskbar + title bar)."""
    on = ctypes.c_int(1)
    dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), 20, ctypes.byref(on), 4)  # immersive dark mode
    r, g, b = int(BG[1:3], 16), int(BG[3:5], 16), int(BG[5:7], 16)
    colour = ctypes.c_int(r | (g << 8) | (b << 16))
    dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), 35, ctypes.byref(colour), 4)  # caption colour (Win 11)
    dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), 34, ctypes.byref(colour), 4)  # border colour (Win 11)
    if ICON.exists():
        for which, size in ((1, 32), (0, 16)):  # ICON_BIG, ICON_SMALL
            hicon = user32.LoadImageW(None, str(ICON), 1, size, size, 0x10)  # IMAGE_ICON, LR_LOADFROMFILE
            if hicon:
                user32.SendMessageW(hwnd, 0x80, which, hicon)  # WM_SETICON


def main() -> None:
    ap = argparse.ArgumentParser(prog="iris.desktop")
    ap.add_argument("--delay", type=float, default=0, help="seconds to wait before starting (sign-in)")
    args = ap.parse_args()

    # One window: if Iris is already open, bring it forward and leave.
    kernel32.CreateMutexW(None, False, "Local\\Iris.Desktop.Window")
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        hwnd = user32.FindWindowW(None, TITLE)
        if hwnd:
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
        return

    if args.delay > 0:
        time.sleep(args.delay)

    cfg = config.load()
    url = f"http://{cfg['server']['host']}:{cfg['server']['port']}/"
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    if not ensure_runner(url):
        user32.MessageBoxW(None, "Iris couldn't start its background runner. See data/iris.log.", TITLE, 0x10)
        return

    import webview

    state_file = config.ROOT / "data" / "window.json"
    try:
        geo = json.loads(state_file.read_text())
    except (OSError, ValueError):
        geo = {}
    window = webview.create_window(
        TITLE, url + "?app=1",
        width=geo.get("width", 1600), height=geo.get("height", 980), x=geo.get("x"), y=geo.get("y"),
        min_size=(1080, 700), background_color=BG, text_select=True,
    )

    def shown():
        for _ in range(40):
            hwnd = own_window()
            if hwnd:
                style_window(hwnd)
                if geo.get("maximized"):
                    user32.ShowWindow(hwnd, 3)  # SW_MAXIMIZE
                return
            time.sleep(0.05)

    def closing():
        hwnd = own_window()
        try:
            data = {"maximized": bool(hwnd and user32.IsZoomed(hwnd))}
            if not data["maximized"]:
                data.update(width=window.width, height=window.height, x=window.x, y=window.y)
            else:
                data.update({k: geo[k] for k in ("width", "height", "x", "y") if k in geo})
            state_file.write_text(json.dumps(data))
        except Exception:
            pass

    window.events.shown += shown
    window.events.closing += closing
    webview.start(gui="edgechromium", private_mode=False, storage_path=str(config.ROOT / "data" / "webview"))


if __name__ == "__main__":
    main()
