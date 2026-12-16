"""Pure-Python Windows desktop automation using Win32 SendInput and UI Automation."""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import logging
import os
import shlex
import subprocess
import sys
import time
import unicodedata
import webbrowser
from contextlib import contextmanager
from typing import Any, Iterator
from urllib.parse import urlparse

from automation.app_locator import AppLocator, is_active_window_target

logger = logging.getLogger(__name__)

_DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)
_DWMWA_CLOAKED = 14
_SW_RESTORE = 9

_INPUT_MOUSE = 0
_INPUT_KEYBOARD = 1

_MOUSEEVENTF_MOVE = 0x0001
_MOUSEEVENTF_LEFTDOWN = 0x0002
_MOUSEEVENTF_LEFTUP = 0x0004
_MOUSEEVENTF_RIGHTDOWN = 0x0008
_MOUSEEVENTF_RIGHTUP = 0x0010
_MOUSEEVENTF_MIDDLEDOWN = 0x0020
_MOUSEEVENTF_MIDDLEUP = 0x0040
_MOUSEEVENTF_ABSOLUTE = 0x8000
_MOUSEEVENTF_VIRTUALDESK = 0x4000

_KEYEVENTF_EXTENDEDKEY = 0x0001
_KEYEVENTF_KEYUP = 0x0002
_KEYEVENTF_UNICODE = 0x0004

_CF_UNICODETEXT = 13
_GMEM_MOVEABLE = 0x0002

_SM_XVIRTUALSCREEN = 76
_SM_YVIRTUALSCREEN = 77
_SM_CXVIRTUALSCREEN = 78
_SM_CYVIRTUALSCREEN = 79
_MONITOR_DEFAULTTONULL = 0

_INTERACTIVE_UIA_TYPES = frozenset({
    50000,  # Button
    50002,  # CheckBox
    50003,  # ComboBox
    50004,  # Edit
    50005,  # Hyperlink
    50007,  # ListItem
    50011,  # MenuItem
    50013,  # RadioButton
    50019,  # TabItem
    50024,  # TreeItem
    50031,  # SplitButton
})

_UIA_TYPE_NAMES = {
    50000: "Button",
    50002: "CheckBox",
    50003: "ComboBox",
    50004: "Edit",
    50005: "Hyperlink",
    50006: "Image",
    50007: "ListItem",
    50011: "MenuItem",
    50013: "RadioButton",
    50019: "TabItem",
    50020: "Text",
    50024: "TreeItem",
    50030: "Document",
    50031: "SplitButton",
}

_VK_MAP: dict[str, int] = {
    "ctrl": 0x11, "control": 0x11,
    "alt": 0x12, "menu": 0x12,
    "shift": 0x10,
    "win": 0x5B, "lwin": 0x5B, "super": 0x5B,
    "enter": 0x0D, "return": 0x0D,
    "tab": 0x09,
    "esc": 0x1B, "escape": 0x1B,
    "space": 0x20,
    "backspace": 0x08, "back": 0x08,
    "delete": 0x2E, "del": 0x2E,
    "insert": 0x2D, "ins": 0x2D,
    "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pgup": 0x21,
    "pagedown": 0x22, "pgdn": 0x22,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "capslock": 0x14, "printscreen": 0x2C,
    **{f"f{i}": 0x6F + i for i in range(1, 13)},
    **{chr(c): c for c in range(ord("a"), ord("z") + 1)},
    **{chr(c): c for c in range(ord("0"), ord("9") + 1)},
    ";": 0xBA, "=": 0xBB, ",": 0xBC, "-": 0xBD, ".": 0xBE,
    "/": 0xBF, "`": 0xC0, "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE,
}
# Map lowercase letter lookup cleanly
for _ch in range(ord("a"), ord("z") + 1):
    _VK_MAP[chr(_ch)] = _ch - 32

_EXTENDED_VKS = frozenset({0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B})


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", ctypes.c_ulong),
        ("wParamL", ctypes.c_ushort),
        ("wParamH", ctypes.c_ushort),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_ulong),
        ("ii", _INPUT_UNION),
    ]


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


def _normalize_label(text: str | None) -> str:
    if not text:
        return ""
    norm = unicodedata.normalize("NFKC", str(text))
    return " ".join(norm.strip().lower().split())


@contextmanager
def _per_monitor_dpi() -> Iterator[None]:
    if sys.platform != "win32":
        yield
        return
    user32 = ctypes.windll.user32
    setter = getattr(user32, "SetThreadDpiAwarenessContext", None)
    if setter is None:
        yield
        return
    setter.argtypes = [ctypes.c_void_p]
    setter.restype = ctypes.c_void_p
    prev = setter(_DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)
    try:
        yield
    finally:
        if prev:
            setter(prev)


def _send_inputs(inputs: list[_INPUT]) -> None:
    if sys.platform != "win32" or not inputs:
        return
    arr = (_INPUT * len(inputs))(*inputs)
    ctypes.windll.user32.SendInput(len(inputs), arr, ctypes.sizeof(_INPUT))


def _get_hwnd_process_name(hwnd: int) -> str:
    if sys.platform != "win32" or not hwnd:
        return ""
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        pid = ctypes.wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return ""
        handle = kernel32.OpenProcess(0x1000, False, pid.value)
        if not handle:
            return ""
        try:
            buf_len = ctypes.wintypes.DWORD(260)
            buf = ctypes.create_unicode_buffer(260)
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(buf_len)):
                return os.path.basename(buf.value).lower()
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        pass
    return ""


def _is_cloaked(hwnd: int) -> bool:
    try:
        cloaked = ctypes.c_int(0)
        hr = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            hwnd, _DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
        )
        return hr == 0 and bool(cloaked.value)
    except Exception:
        return False


def _get_window_title(hwnd: int) -> str:
    user32 = ctypes.windll.user32
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


class DesktopAutomation:
    """Direct pure-Python Windows desktop automation and utility driver."""

    def __init__(self, locator: AppLocator | None = None) -> None:
        self.locator = locator if locator is not None else AppLocator()

    # ---- Window Management ------------------------------------------------
    def list_windows(self) -> dict[str, Any]:
        if sys.platform != "win32":
            return {"success": False, "error": "Windows desktop automation requires win32."}

        user32 = ctypes.windll.user32
        fg_hwnd = int(user32.GetForegroundWindow() or 0)
        windows: list[dict[str, Any]] = []

        def enum_proc(hwnd: int, _extra: int) -> bool:
            if not user32.IsWindowVisible(hwnd) or _is_cloaked(hwnd):
                return True
            title = _get_window_title(hwnd).strip()
            if not title:
                return True
            proc = _get_hwnd_process_name(hwnd)
            windows.append({
                "hwnd": int(hwnd),
                "title": title,
                "process": proc,
                "active": int(hwnd) == fg_hwnd,
            })
            return True

        enum_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        user32.EnumWindows(enum_type(enum_proc), 0)
        return {"success": True, "windows": windows}

    def _find_window_hwnd(self, target: str | int | None) -> int | None:
        if sys.platform != "win32":
            return None
        user32 = ctypes.windll.user32
        if target is None or is_active_window_target(str(target)):
            fg = int(user32.GetForegroundWindow() or 0)
            return fg or None

        if isinstance(target, int) or (isinstance(target, str) and target.strip().isdigit()):
            hwnd = int(str(target).strip())
            return hwnd if user32.IsWindow(hwnd) else None

        query = str(target).strip()
        target_spec = self.locator.find_target(query)
        expected_procs: set[str] = set()
        if target_spec:
            if target_spec.process_name:
                expected_procs.add(target_spec.process_name.lower())
            expected_procs.update(b.lower() for b in target_spec.binary_names if b.lower().endswith(".exe"))
        elif query.lower().endswith(".exe"):
            expected_procs.add(query.lower())

        query_lower = query.lower()
        title_hint = target_spec.window_title.lower() if (target_spec and target_spec.window_title) else query_lower

        listing = self.list_windows()
        windows = listing.get("windows", []) if listing.get("success") else []

        # 1. Exact process match
        if expected_procs:
            for win in windows:
                if win["process"] in expected_procs:
                    return int(win["hwnd"])

        # 2. Substring match on title or process name
        for win in windows:
            if title_hint in win["title"].lower() or query_lower in win["process"]:
                return int(win["hwnd"])
        return None

    def focus_window(self, target: str | int) -> dict[str, Any]:
        if sys.platform != "win32":
            return {"success": False, "error": "Windows desktop automation requires win32."}

        hwnd = self._find_window_hwnd(target)
        if not hwnd:
            return {"success": False, "error": f"No visible window found matching '{target}'."}

        user32 = ctypes.windll.user32
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, _SW_RESTORE)

        fg_hwnd = user32.GetForegroundWindow()
        if fg_hwnd != hwnd:
            fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
            cur_tid = ctypes.windll.kernel32.GetCurrentThreadId()
            attached = False
            if fg_tid and fg_tid != cur_tid:
                attached = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
            try:
                user32.BringWindowToTop(hwnd)
                user32.SetForegroundWindow(hwnd)
            finally:
                if attached:
                    user32.AttachThreadInput(cur_tid, fg_tid, False)

            if user32.GetForegroundWindow() != hwnd:
                # Harmless Alt press unlocks foreground restriction on Windows.
                alt_down = _INPUT(type=_INPUT_KEYBOARD, ii=_INPUT_UNION(ki=_KEYBDINPUT(wVk=0x12)))
                alt_up = _INPUT(type=_INPUT_KEYBOARD, ii=_INPUT_UNION(ki=_KEYBDINPUT(wVk=0x12, dwFlags=_KEYEVENTF_KEYUP)))
                _send_inputs([alt_down, alt_up])
                user32.SetForegroundWindow(hwnd)

        time.sleep(0.08)
        title = _get_window_title(hwnd)
        proc = _get_hwnd_process_name(hwnd)
        is_fg = int(user32.GetForegroundWindow() or 0) == hwnd
        if not is_fg:
            return {"success": False, "error": f"Could not focus window '{title or target}'."}
        return {"success": True, "hwnd": hwnd, "title": title, "process": proc}

    def open_app(self, app_name: str, focus_existing: bool = True) -> dict[str, Any]:
        name = (app_name or "").strip()
        if not name:
            return {"success": False, "error": "app_name is required."}

        if focus_existing:
            existing = self._find_window_hwnd(name)
            if existing:
                res = self.focus_window(existing)
                if res.get("success"):
                    return {"success": True, "action": "focused_existing", **res}

        resolved = self.locator.locate(name)
        try:
            if resolved:
                if resolved.lower().startswith("explorer.exe "):
                    args = shlex.split(resolved, posix=False)
                    subprocess.Popen(args)
                else:
                    subprocess.Popen([resolved])
            elif sys.platform == "win32":
                os.startfile(name)
            else:
                return {"success": False, "error": f"Could not locate '{name}'."}
        except Exception as exc:
            return {"success": False, "error": f"Failed to launch '{name}': {exc}"}

        # Wait briefly for a window matching the app to appear
        deadline = time.monotonic() + 2.5
        while time.monotonic() < deadline:
            hwnd = self._find_window_hwnd(name)
            if hwnd:
                return {
                    "success": True,
                    "action": "launched",
                    "app": name,
                    "hwnd": hwnd,
                    "title": _get_window_title(hwnd),
                    "process": _get_hwnd_process_name(hwnd),
                }
            time.sleep(0.15)

        return {"success": True, "action": "launched", "app": name, "resolved": resolved or name}

    def open_url(self, url: str) -> dict[str, Any]:
        raw = (url or "").strip()
        if not raw:
            return {"success": False, "error": "url is required."}
        parsed = urlparse(raw)
        if not parsed.scheme:
            raw = f"https://{raw}"
            parsed = urlparse(raw)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            return {"success": False, "error": f"Only http:// and https:// URLs are allowed (got '{url}')."}

        try:
            opened = webbrowser.open(raw, new=2)
            if not opened and sys.platform == "win32":
                os.startfile(raw)
            time.sleep(0.3)
            return {"success": True, "url": raw}
        except Exception as exc:
            return {"success": False, "error": f"Failed to open URL '{raw}': {exc}"}

    # ---- UI Automation & Mouse/Keyboard ----------------------------------
    def _collect_uia_elements(self, hwnd: int) -> list[dict[str, Any]]:
        if sys.platform != "win32":
            return []
        import uiautomation as uia

        with _per_monitor_dpi():
            with uia.UIAutomationInitializerInThread():
                client = uia.uiautomation._AutomationClient.instance().IUIAutomation
                root = client.ElementFromHandle(hwnd)
                if not root:
                    return []
                cache = client.CreateCacheRequest()
                for prop_id in (
                    uia.PropertyId.NameProperty,
                    uia.PropertyId.BoundingRectangleProperty,
                    uia.PropertyId.IsOffscreenProperty,
                    uia.PropertyId.IsEnabledProperty,
                    uia.PropertyId.ControlTypeProperty,
                ):
                    cache.AddProperty(prop_id)
                arr = root.FindAllBuildCache(4, client.ControlViewCondition, cache)
                if arr is None:
                    return []

                elements: list[dict[str, Any]] = []
                for idx in range(arr.Length):
                    el = arr.GetElement(idx)
                    if bool(el.CachedIsOffscreen):
                        continue
                    name = (el.CachedName or "").strip()
                    if not name:
                        continue
                    ctype = int(el.CachedControlType or 0)
                    r = el.CachedBoundingRectangle
                    left, top, right, bottom = int(round(r.left)), int(round(r.top)), int(round(r.right)), int(round(r.bottom))
                    if right <= left or bottom <= top:
                        continue
                    elements.append({
                        "name": name,
                        "type": _UIA_TYPE_NAMES.get(ctype, str(ctype)),
                        "type_id": ctype,
                        "interactive": ctype in _INTERACTIVE_UIA_TYPES,
                        "enabled": bool(el.CachedIsEnabled),
                        "rect": [left, top, right, bottom],
                        "center": [(left + right) // 2, (top + bottom) // 2],
                    })
                return elements

    def list_ui_elements(self, window: str | int | None = None, max_elements: int = 60) -> dict[str, Any]:
        hwnd = self._find_window_hwnd(window)
        if not hwnd:
            return {"success": False, "error": f"No visible window found for '{window or 'active'}'."}
        try:
            raw = self._collect_uia_elements(hwnd)
        except Exception as exc:
            return {"success": False, "error": f"UI element inspection failed: {exc}"}

        limit = max(1, min(150, int(max_elements)))
        interactive = [e for e in raw if e["interactive"]]
        other = [e for e in raw if not e["interactive"]]
        ordered = (interactive + other)[:limit]
        compact = [
            {
                "name": e["name"],
                "type": e["type"],
                "center": e["center"],
                "enabled": e["enabled"],
            }
            for e in ordered
        ]
        return {
            "success": True,
            "window_title": _get_window_title(hwnd),
            "count": len(compact),
            "truncated": len(raw) > limit,
            "elements": compact,
        }

    def _click_at(self, x: int, y: int, button: str = "left", double: bool = False) -> dict[str, Any]:
        if sys.platform != "win32":
            return {"success": False, "error": "Windows desktop automation requires win32."}

        user32 = ctypes.windll.user32
        with _per_monitor_dpi():
            pt = _POINT(int(x), int(y))
            if not user32.MonitorFromPoint(pt, _MONITOR_DEFAULTTONULL):
                return {"success": False, "error": f"Coordinates ({x}, {y}) are outside visible monitors."}

            vx = user32.GetSystemMetrics(_SM_XVIRTUALSCREEN)
            vy = user32.GetSystemMetrics(_SM_YVIRTUALSCREEN)
            vw = max(1, user32.GetSystemMetrics(_SM_CXVIRTUALSCREEN))
            vh = max(1, user32.GetSystemMetrics(_SM_CYVIRTUALSCREEN))
            abs_x = int(round(((x - vx) * 65535) / max(1, vw - 1)))
            abs_y = int(round(((y - vy) * 65535) / max(1, vh - 1)))

            btn = (button or "left").strip().lower()
            if btn == "right":
                down_flag, up_flag = _MOUSEEVENTF_RIGHTDOWN, _MOUSEEVENTF_RIGHTUP
            elif btn == "middle":
                down_flag, up_flag = _MOUSEEVENTF_MIDDLEDOWN, _MOUSEEVENTF_MIDDLEUP
            else:
                down_flag, up_flag = _MOUSEEVENTF_LEFTDOWN, _MOUSEEVENTF_LEFTUP

            move_flags = _MOUSEEVENTF_MOVE | _MOUSEEVENTF_ABSOLUTE | _MOUSEEVENTF_VIRTUALDESK
            clicks = 2 if double else 1
            events = [_INPUT(type=_INPUT_MOUSE, ii=_INPUT_UNION(mi=_MOUSEINPUT(dx=abs_x, dy=abs_y, dwFlags=move_flags)))]
            for _ in range(clicks):
                events.append(_INPUT(type=_INPUT_MOUSE, ii=_INPUT_UNION(mi=_MOUSEINPUT(dwFlags=down_flag))))
                events.append(_INPUT(type=_INPUT_MOUSE, ii=_INPUT_UNION(mi=_MOUSEINPUT(dwFlags=up_flag))))
            _send_inputs(events)
        return {"success": True, "x": int(x), "y": int(y), "button": btn, "double": bool(double)}

    def click(
        self,
        target: str | None = None,
        x: int | None = None,
        y: int | None = None,
        button: str = "left",
        double: bool = False,
        window: str | int | None = None,
    ) -> dict[str, Any]:
        if window is not None:
            focus_res = self.focus_window(window)
            if not focus_res.get("success"):
                return focus_res

        if x is not None and y is not None:
            return self._click_at(int(x), int(y), button=button, double=double)

        label = (target or "").strip()
        if not label:
            return {"success": False, "error": "Provide either target control name or x/y coordinates."}

        hwnd = self._find_window_hwnd(window)
        if not hwnd:
            return {"success": False, "error": "No active target window found."}
        if window is None:
            self.focus_window(hwnd)

        elements = self._collect_uia_elements(hwnd)
        norm_target = _normalize_label(label)
        exact = [e for e in elements if _normalize_label(e["name"]) == norm_target and e["enabled"]]
        partial = [e for e in elements if norm_target in _normalize_label(e["name"]) and e["enabled"]]
        matches = exact or partial
        if not matches:
            return {"success": False, "error": f"Control '{label}' not found in '{_get_window_title(hwnd)}'."}

        interactive = [m for m in matches if m["interactive"]]
        chosen = interactive[0] if interactive else matches[0]
        cx, cy = chosen["center"]
        res = self._click_at(cx, cy, button=button, double=double)
        if res.get("success"):
            res["target"] = chosen["name"]
            res["type"] = chosen["type"]
        return res

    def press_keys(self, keys: str, window: str | int | None = None) -> dict[str, Any]:
        if sys.platform != "win32":
            return {"success": False, "error": "Windows desktop automation requires win32."}

        combo = (keys or "").strip()
        if not combo:
            return {"success": False, "error": "keys is required."}

        if window is not None:
            focus_res = self.focus_window(window)
            if not focus_res.get("success"):
                return focus_res

        parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
        if not parts:
            return {"success": False, "error": f"Invalid key combination '{keys}'."}

        vks: list[int] = []
        for part in parts:
            vk = _VK_MAP.get(part)
            if vk is None:
                return {"success": False, "error": f"Unsupported key '{part}' in '{keys}'."}
            vks.append(vk)

        events: list[_INPUT] = []
        for vk in vks:
            flags = _KEYEVENTF_EXTENDEDKEY if vk in _EXTENDED_VKS else 0
            events.append(_INPUT(type=_INPUT_KEYBOARD, ii=_INPUT_UNION(ki=_KEYBDINPUT(wVk=vk, dwFlags=flags))))
        for vk in reversed(vks):
            flags = _KEYEVENTF_KEYUP | (_KEYEVENTF_EXTENDEDKEY if vk in _EXTENDED_VKS else 0)
            events.append(_INPUT(type=_INPUT_KEYBOARD, ii=_INPUT_UNION(ki=_KEYBDINPUT(wVk=vk, dwFlags=flags))))
        _send_inputs(events)
        time.sleep(0.05)
        return {"success": True, "keys": combo}

    def type_text(
        self,
        text: str,
        window: str | int | None = None,
        clear_first: bool = False,
        press_enter: bool = False,
    ) -> dict[str, Any]:
        if sys.platform != "win32":
            return {"success": False, "error": "Windows desktop automation requires win32."}

        if window is not None:
            focus_res = self.focus_window(window)
            if not focus_res.get("success"):
                return focus_res

        if clear_first:
            self.press_keys("ctrl+a")
            self.press_keys("backspace")

        content = str(text or "")
        if len(content) > 100 or "\n" in content:
            clip_res = self.set_clipboard(content)
            if not clip_res.get("success"):
                return clip_res
            self.press_keys("ctrl+v")
            time.sleep(0.08)
        elif content:
            events: list[_INPUT] = []
            for ch in content:
                code = ord(ch)
                events.append(_INPUT(type=_INPUT_KEYBOARD, ii=_INPUT_UNION(ki=_KEYBDINPUT(wScan=code, dwFlags=_KEYEVENTF_UNICODE))))
                events.append(_INPUT(type=_INPUT_KEYBOARD, ii=_INPUT_UNION(ki=_KEYBDINPUT(wScan=code, dwFlags=_KEYEVENTF_UNICODE | _KEYEVENTF_KEYUP))))
            _send_inputs(events)

        if press_enter:
            self.press_keys("enter")

        return {"success": True, "chars": len(content), "pressed_enter": bool(press_enter)}

    # ---- Clipboard --------------------------------------------------------
    def get_clipboard(self) -> dict[str, Any]:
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

    def set_clipboard(self, text: str) -> dict[str, Any]:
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

    def clipboard(self, action: str = "get", text: str | None = None) -> dict[str, Any]:
        mode = (action or "get").strip().lower()
        if mode == "get":
            return self.get_clipboard()
        if mode == "set":
            if text is None:
                return {"success": False, "error": "text is required when action='set'."}
            return self.set_clipboard(text)
        return {"success": False, "error": f"Unknown clipboard action '{action}'. Use 'get' or 'set'."}
