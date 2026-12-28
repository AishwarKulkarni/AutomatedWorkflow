"""Windows clipboard get/set helpers extracted from legacy `desktop.py`."""

from __future__ import annotations

import ctypes
import sys
from typing import Any

_CF_UNICODETEXT = 13
_GMEM_MOVEABLE = 0x0002


def get_clipboard() -> dict[str, Any]:
    if sys.platform != "win32":
        return {"success": False, "error": "Windows clipboard requires win32."}
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    if not user32.OpenClipboard(None):
        return {"success": False, "error": "Could not open clipboard."}
    try:
        if not user32.IsClipboardFormatAvailable(_CF_UNICODETEXT):
            return {"success": True, "text": ""}
        handle = user32.GetClipboardData(_CF_UNICODETEXT)
        if not handle:
            return {"success": True, "text": ""}
        kernel32.GlobalLock.restype = ctypes.c_void_p
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return {"success": True, "text": ""}
        try:
            text = ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(handle)
        return {"success": True, "text": text}
    finally:
        user32.CloseClipboard()


def set_clipboard(text: str) -> dict[str, Any]:
    if sys.platform != "win32":
        return {"success": False, "error": "Windows clipboard requires win32."}
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    data = str(text or "")
    encoded = data.encode("utf-16-le") + b"\x00\x00"
    h_mem = kernel32.GlobalAlloc(_GMEM_MOVEABLE, len(encoded))
    if not h_mem:
        return {"success": False, "error": "GlobalAlloc failed for clipboard."}
    kernel32.GlobalLock.restype = ctypes.c_void_p
    ptr = kernel32.GlobalLock(h_mem)
    if not ptr:
        kernel32.GlobalFree(h_mem)
        return {"success": False, "error": "GlobalLock failed for clipboard."}
    ctypes.memmove(ptr, encoded, len(encoded))
    kernel32.GlobalUnlock(h_mem)

    if not user32.OpenClipboard(None):
        kernel32.GlobalFree(h_mem)
        return {"success": False, "error": "Could not open clipboard."}
    try:
        user32.EmptyClipboard()
        if not user32.SetClipboardData(_CF_UNICODETEXT, h_mem):
            kernel32.GlobalFree(h_mem)
            return {"success": False, "error": "SetClipboardData failed."}
        return {"success": True, "chars": len(data)}
    finally:
        user32.CloseClipboard()


def clipboard(action: str = "get", text: str | None = None) -> dict[str, Any]:
    mode = (action or "get").strip().lower()
    if mode == "get":
        return get_clipboard()
    if mode == "set":
        if text is None:
            return {"success": False, "error": "text is required when action='set'."}
        return set_clipboard(text)
    return {"success": False, "error": f"Unknown clipboard action '{action}'. Use 'get' or 'set'."}
