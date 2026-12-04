"""Real application icons: pulled from an executable's resources, cached as PNG."""

from __future__ import annotations

import ctypes
import hashlib
import io
import logging
from ctypes import wintypes
from pathlib import Path

log = logging.getLogger("iris.icons")

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None

user32 = ctypes.WinDLL("user32")
gdi32 = ctypes.WinDLL("gdi32")


class ICONINFO(ctypes.Structure):
    _fields_ = [("fIcon", wintypes.BOOL), ("xHotspot", wintypes.DWORD), ("yHotspot", wintypes.DWORD),
                ("hbmMask", wintypes.HBITMAP), ("hbmColor", wintypes.HBITMAP)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


user32.PrivateExtractIconsW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                        ctypes.POINTER(wintypes.HICON), ctypes.POINTER(wintypes.UINT),
                                        wintypes.UINT, wintypes.UINT]
user32.PrivateExtractIconsW.restype = wintypes.UINT
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC  # 64-bit handle: never let ctypes truncate it to int
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.GetIconInfo.argtypes = [wintypes.HICON, ctypes.POINTER(ICONINFO)]
user32.DestroyIcon.argtypes = [wintypes.HICON]
gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p,
                            ctypes.c_void_p, wintypes.UINT]
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]


def _extract(path: str, size: int) -> bytes | None:
    if Image is None:
        return None
    hicon = wintypes.HICON()
    iid = wintypes.UINT()
    n = user32.PrivateExtractIconsW(path, 0, size, size, ctypes.byref(hicon), ctypes.byref(iid), 1, 0)
    if n < 1 or not hicon:
        return None
    info = ICONINFO()
    try:
        if not user32.GetIconInfo(hicon, ctypes.byref(info)) or not info.hbmColor:
            return None
        bmi = BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(bmi)
        bmi.biWidth = size
        bmi.biHeight = -size  # top-down
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        buf = ctypes.create_string_buffer(size * size * 4)
        hdc = user32.GetDC(None)
        try:
            if not gdi32.GetDIBits(hdc, info.hbmColor, 0, size, buf, ctypes.byref(bmi), 0):
                return None
        finally:
            user32.ReleaseDC(None, hdc)
        img = Image.frombuffer("RGBA", (size, size), buf.raw, "raw", "BGRA", 0, 1)
        if img.getchannel("A").getextrema() == (0, 0):  # legacy icon without alpha: treat as opaque
            img.putalpha(255)
        out = io.BytesIO()
        img.save(out, "PNG", optimize=True)
        return out.getvalue()
    finally:
        if info.hbmColor:
            gdi32.DeleteObject(info.hbmColor)
        if info.hbmMask:
            gdi32.DeleteObject(info.hbmMask)
        user32.DestroyIcon(hicon)


class IconCache:
    def __init__(self, folder: Path):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)

    def png(self, exe_path: str, size: int = 64) -> bytes | None:
        if not exe_path:
            return None
        name = hashlib.blake2s(f"{exe_path.lower()}|{size}".encode(), digest_size=10).hexdigest() + ".png"
        f = self.folder / name
        if f.exists():
            return f.read_bytes()
        try:
            data = _extract(exe_path, size)
        except Exception as exc:
            log.debug("icon extraction failed for %s: %s", exe_path, exc)
            data = None
        if data:
            f.write_bytes(data)
        return data
