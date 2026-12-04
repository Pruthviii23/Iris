"""Small Win32 helpers via ctypes (no pywin32 dependency)."""

from __future__ import annotations

import ctypes
import functools
import sys
from ctypes import wintypes

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    version = ctypes.WinDLL("version", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    kernel32.GetTickCount64.restype = ctypes.c_ulonglong


def foreground() -> tuple[int, str] | None:
    """(pid, window title) of the focused window, or None."""
    if not IS_WINDOWS:
        return None
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return pid.value, buf.value


def idle_seconds() -> float:
    """Seconds since the last keyboard or mouse input (system-wide)."""
    if not IS_WINDOWS:
        return 0.0
    info = LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(info)
    if not user32.GetLastInputInfo(ctypes.byref(info)):
        return 0.0
    # dwTime is a 32-bit tick count; compare in the same width.
    now = kernel32.GetTickCount64() & 0xFFFFFFFF
    return ((now - info.dwTime) & 0xFFFFFFFF) / 1000.0


@functools.lru_cache(maxsize=512)
def file_description(path: str) -> str | None:
    """The 'FileDescription' from an executable's version resource, e.g. 'Google Chrome'."""
    if not IS_WINDOWS or not path:
        return None
    try:
        size = version.GetFileVersionInfoSizeW(path, None)
        if not size:
            return None
        buf = ctypes.create_string_buffer(size)
        if not version.GetFileVersionInfoW(path, 0, size, buf):
            return None
        lp = ctypes.c_void_p()
        ln = wintypes.UINT()
        if not version.VerQueryValueW(buf, r"\VarFileInfo\Translation", ctypes.byref(lp), ctypes.byref(ln)) or not ln.value:
            return None
        lang, cp = ctypes.cast(lp, ctypes.POINTER(ctypes.c_uint16 * 2)).contents
        key = rf"\StringFileInfo\{lang:04x}{cp:04x}\FileDescription"
        if not version.VerQueryValueW(buf, key, ctypes.byref(lp), ctypes.byref(ln)) or not ln.value:
            return None
        desc = ctypes.wstring_at(lp, ln.value).rstrip("\x00").strip()
        return desc or None
    except Exception:
        return None


class _Snapshot:
    """All processes in one NtQuerySystemInformation call (what Task Manager does).

    Far cheaper than opening every process: one syscall, no per-process
    handles, no access-denied fallbacks for protected processes.
    """

    SYSTEM_PROCESS_INFORMATION = 5
    STATUS_INFO_LENGTH_MISMATCH = 0xC0000004

    def __init__(self):
        import struct

        self._struct = struct
        self._ntdll = ctypes.WinDLL("ntdll")
        self._ntdll.NtQuerySystemInformation.restype = ctypes.c_ulong
        self._size = 1 << 20
        self._buf = ctypes.create_string_buffer(self._size)

    def read(self) -> list[tuple]:
        """[(pid, name, threads, private_ws, cpu_100ns, create_100ns, io_read, io_write)]"""
        ret = wintypes.ULONG()
        while True:
            status = self._ntdll.NtQuerySystemInformation(
                self.SYSTEM_PROCESS_INFORMATION, self._buf, self._size, ctypes.byref(ret))
            if status == self.STATUS_INFO_LENGTH_MISMATCH:
                self._size = max(self._size * 2, ret.value + 65536)
                self._buf = ctypes.create_string_buffer(self._size)
                continue
            if status != 0:
                raise OSError(f"NtQuerySystemInformation failed: 0x{status:08x}")
            break
        raw = self._buf.raw[: ret.value]
        base = ctypes.addressof(self._buf)
        unpack = self._struct.unpack_from
        out = []
        off = 0
        while True:
            nxt, nthreads, private_ws = unpack("<IIq", raw, off)
            create, user, kernel = unpack("<qqq", raw, off + 32)
            name_len = unpack("<H", raw, off + 56)[0]
            name_ptr = unpack("<Q", raw, off + 64)[0]
            pid = unpack("<Q", raw, off + 80)[0]
            io_read, io_write = unpack("<qq", raw, off + 232)
            if name_ptr and name_len:
                # The name buffer lives inside our own buffer; read it from there.
                rel = name_ptr - base
                name = raw[rel: rel + name_len].decode("utf-16-le", "replace") if 0 <= rel < len(raw) else ""
            else:
                name = "System Idle Process" if pid == 0 else ""
            out.append((pid, name, nthreads, private_ws, user + kernel, create, io_read, io_write))
            if not nxt:
                break
            off += nxt
        return out


def process_snapshot() -> "_Snapshot | None":
    if not IS_WINDOWS or ctypes.sizeof(ctypes.c_void_p) != 8:
        return None
    return _Snapshot()


def recycle_bin() -> tuple[int, int] | None:
    """(bytes, item count) across all drives' recycle bins."""
    if not IS_WINDOWS:
        return None

    class SHQUERYRBINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("i64Size", ctypes.c_longlong), ("i64NumItems", ctypes.c_longlong)]

    info = SHQUERYRBINFO()
    info.cbSize = ctypes.sizeof(info)
    if shell32.SHQueryRecycleBinW(None, ctypes.byref(info)) != 0:
        return None
    return info.i64Size, info.i64NumItems
