"""Pure ctypes Windows 11 OSDriver implementation (SendInput, ClipCursor, GetAsyncKeyState)."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import sys
import time
from pathlib import Path

from drivers.apps import open_allowed_target
from drivers.base import InvokeResult, OSDriver, OpenResult, Rect, ScreenFrame, UiaControl, UserInputState, WindowInfo

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_WHEEL = 0x0800
WHEEL_DELTA = 120

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
MAX_PATH_BUF = 1024

_MOD_VKS: dict[str, int] = {
    "ctrl": 0x11,
    "alt": 0x12,
    "shift": 0x10,
    "win": 0x5B,
}

_KEY_VKS: dict[str, int] = {
    "enter": 0x0D,
    "return": 0x0D,
    "tab": 0x09,
    "space": 0x20,
    "esc": 0x1B,
    "escape": 0x1B,
    "backspace": 0x08,
    "delete": 0x2E,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "=": 0xBB, "-": 0xBD, ".": 0xBE, ",": 0xBC, "/": 0xBF, "[": 0xDB, "]": 0xDD,
}
for _c in "abcdefghijklmnopqrstuvwxyz":
    _KEY_VKS[_c] = ord(_c.upper())
for _d in "0123456789":
    _KEY_VKS[_d] = ord(_d)
for _n in range(1, 13):
    _KEY_VKS[f"f{_n}"] = 0x70 + (_n - 1)


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wt.LONG),
        ("dy", wt.LONG),
        ("mouseData", wt.DWORD),
        ("dwFlags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wt.WORD),
        ("wScan", wt.WORD),
        ("dwFlags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _INPUT_UNION)]


def _query_process_exe_path(pid: int) -> str:
    if sys.platform != "win32" or pid <= 0:
        return ""
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = wt.DWORD(MAX_PATH_BUF)
        buf = ctypes.create_unicode_buffer(MAX_PATH_BUF)
        ok = kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
        return buf.value if ok else ""
    finally:
        kernel32.CloseHandle(handle)


def _send_inputs(inputs: list[_INPUT]) -> int:
    arr_t = _INPUT * len(inputs)
    arr = arr_t(*inputs)
    return int(ctypes.windll.user32.SendInput(len(inputs), arr, ctypes.sizeof(_INPUT)))


def _vk_input(vk: int, *, key_up: bool = False) -> _INPUT:
    inp = _INPUT(type=INPUT_KEYBOARD)
    inp.ki = _KEYBDINPUT(wVk=vk, wScan=0, dwFlags=KEYEVENTF_KEYUP if key_up else 0, time=0, dwExtraInfo=0)
    return inp


def _unicode_input(code_unit: int, *, key_up: bool = False) -> _INPUT:
    flags = KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if key_up else 0)
    inp = _INPUT(type=INPUT_KEYBOARD)
    inp.ki = _KEYBDINPUT(wVk=0, wScan=code_unit, dwFlags=flags, time=0, dwExtraInfo=0)
    return inp


class WindowsDriver(OSDriver):
    """Windows 11 OSDriver backed by Win32 ctypes and a persistent UIA worker client."""

    def __init__(self, uia_client=None, *, type_delay_s: float = 0.015) -> None:
        self._uia_client = uia_client
        self._type_delay_s = type_delay_s

    def _require_windows(self) -> None:
        if sys.platform != "win32":
            raise RuntimeError("WindowsDriver is only available on Windows.")

    def foreground_window(self) -> WindowInfo:
        self._require_windows()
        user32 = ctypes.windll.user32
        hwnd = int(user32.GetForegroundWindow())
        if hwnd == 0:
            return WindowInfo(hwnd=0, pid=0, exe_path="", exe_name="", title="", bounds=Rect(0, 0, 0, 0))
        pid = wt.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        exe_path = _query_process_exe_path(int(pid.value))
        exe_name = os.path.basename(exe_path).lower() if exe_path else ""
        title_len = int(user32.GetWindowTextLengthW(hwnd))
        title = ""
        if title_len > 0:
            buf = ctypes.create_unicode_buffer(title_len + 1)
            user32.GetWindowTextW(hwnd, buf, title_len + 1)
            title = buf.value
        rect = wt.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        bounds = Rect(rect.left, rect.top, max(0, rect.right - rect.left), max(0, rect.bottom - rect.top))
        return WindowInfo(hwnd=hwnd, pid=int(pid.value), exe_path=exe_path, exe_name=exe_name, title=title, bounds=bounds)

    def screen_size(self) -> tuple[int, int]:
        self._require_windows()
        user32 = ctypes.windll.user32
        return (int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1)))

    def capture_screen(self) -> ScreenFrame:
        self._require_windows()
        from PyQt6.QtGui import QImage
        from PyQt6.QtWidgets import QApplication

        screen = QApplication.primaryScreen()
        if screen is None:
            return ScreenFrame(0, 0, b"")
        pixmap = screen.grabWindow(0)
        img = pixmap.toImage().convertToFormat(QImage.Format.Format_RGB888)
        ptr = img.bits()
        if ptr is None:
            return ScreenFrame(0, 0, b"")
        ptr.setsize(img.sizeInBytes())
        raw = bytes(ptr)
        w, h = img.width(), img.height()
        bpl = img.bytesPerLine()
        if bpl == w * 3:
            return ScreenFrame(w, h, raw)
        packed = bytearray()
        for row in range(h):
            start = row * bpl
            packed.extend(raw[start : start + w * 3])
        return ScreenFrame(w, h, bytes(packed))

    def cursor_pos(self) -> tuple[int, int]:
        self._require_windows()
        pt = wt.POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
        return (int(pt.x), int(pt.y))

    def set_cursor_pos(self, x: int, y: int) -> None:
        self._require_windows()
        ctypes.windll.user32.SetCursorPos(int(x), int(y))

    def mouse_move(self, x: int, y: int) -> None:
        self.set_cursor_pos(x, y)

    def mouse_click(self, button: str = "left", clicks: int = 1) -> None:
        self._require_windows()
        down_flag = MOUSEEVENTF_RIGHTDOWN if button == "right" else MOUSEEVENTF_LEFTDOWN
        up_flag = MOUSEEVENTF_RIGHTUP if button == "right" else MOUSEEVENTF_LEFTUP
        for _ in range(max(1, clicks)):
            down = _INPUT(type=INPUT_MOUSE)
            down.mi = _MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=down_flag, time=0, dwExtraInfo=0)
            up = _INPUT(type=INPUT_MOUSE)
            up.mi = _MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=up_flag, time=0, dwExtraInfo=0)
            _send_inputs([down, up])

    def mouse_scroll(self, dy: int) -> None:
        self._require_windows()
        # Positive dy scrolls down in Notch schema; Win32 wheel delta is positive for UP.
        delta = int(-dy)
        if delta == 0:
            return
        # Send wheel input via modern SendInput (fixing Opensky's legacy mouse_event)
        inp = _INPUT(type=INPUT_MOUSE)
        inp.mi = _MOUSEINPUT(dx=0, dy=0, mouseData=ctypes.c_uint32(delta).value, dwFlags=MOUSEEVENTF_WHEEL, time=0, dwExtraInfo=0)
        _send_inputs([inp])

    def send_key_chord(self, modifiers: tuple[str, ...], key: str) -> None:
        self._require_windows()
        key_vk = _KEY_VKS.get(key.lower())
        if key_vk is None:
            raise ValueError(f"Unsupported key: {key!r}")
        mod_vks = [_MOD_VKS[m.lower()] for m in modifiers]
        seq = [_vk_input(mv, key_up=False) for mv in mod_vks]
        seq.append(_vk_input(key_vk, key_up=False))
        seq.append(_vk_input(key_vk, key_up=True))
        seq.extend(_vk_input(mv, key_up=True) for mv in reversed(mod_vks))
        _send_inputs(seq)

    def type_text(self, text: str) -> None:
        self._require_windows()
        for ch in text:
            encoded = ch.encode("utf-16-le")
            seq: list[_INPUT] = []
            for i in range(0, len(encoded), 2):
                unit = int.from_bytes(encoded[i : i + 2], "little")
                seq.append(_unicode_input(unit, key_up=False))
                seq.append(_unicode_input(unit, key_up=True))
            _send_inputs(seq)
            if self._type_delay_s > 0:
                time.sleep(self._type_delay_s)

    def pin_cursor(self, rect: Rect | None) -> None:
        self._require_windows()
        user32 = ctypes.windll.user32
        if rect is None:
            user32.ClipCursor(None)
            return
        r = wt.RECT(rect.x, rect.y, rect.x + max(1, rect.w), rect.y + max(1, rect.h))
        user32.ClipCursor(ctypes.byref(r))

    def poll_user_input(self) -> UserInputState:
        self._require_windows()
        user32 = ctypes.windll.user32
        mouse_down = bool(
            (user32.GetAsyncKeyState(0x01) & 0x8000)
            or (user32.GetAsyncKeyState(0x02) & 0x8000)
            or (user32.GetAsyncKeyState(0x04) & 0x8000)
        )
        key_down = False
        for vk in range(0x08, 0xDF):
            if vk in (0x10, 0x11, 0x12, 0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5):
                continue
            if user32.GetAsyncKeyState(vk) & 0x8000:
                key_down = True
                break
        return UserInputState(mouse_down=mouse_down, key_down=key_down)

    def list_controls(self, hwnd: int) -> list[UiaControl]:
        if self._uia_client is None:
            return []
        return self._uia_client.list_controls(hwnd)

    def invoke_control(self, control_id: str) -> InvokeResult:
        if self._uia_client is None:
            return InvokeResult(ok=False, error="UIA worker is not active.")
        return self._uia_client.invoke_control(control_id)

    def open_target(self, target: str) -> OpenResult:
        return open_allowed_target(target)
