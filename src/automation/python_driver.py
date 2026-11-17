"""
python_driver.py — Native pure-Python UI automation driver and safety gate.

Replaces the external AutoHotkey dependency while providing full parity with
the action manifest (ahk_manifest.md), strict foreground window focus verification,
fail-fast safety guarantees, dynamic app launching via AppLocator, and robust
Windows API input/clipboard simulation.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import logging
import os
import re
import subprocess
import time
from dataclasses import dataclass
from typing import Any, Callable

from automation.app_locator import AppLocator, AppTarget, ApplicationNotFoundError

logger = logging.getLogger(__name__)

# ── Win32 Constants & Type Setup (64-bit Safe) ────────────────────────────────

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

SW_HIDE = 0
SW_NORMAL = 1
SW_SHOWMINIMIZED = 2
SW_MAXIMIZE = 3
SW_SHOW = 5
SW_MINIMIZE = 6
SW_RESTORE = 9

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
INPUT_HARDWARE = 2

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_SCANCODE = 0x0008

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

# Configure user32 signatures
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.EnumWindows.restype = wintypes.BOOL

user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wintypes.HWND

user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int

user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int

user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD

user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL

user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL

user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL

user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL

user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL

user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.BringWindowToTop.restype = wintypes.BOOL

user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
user32.AttachThreadInput.restype = wintypes.BOOL

user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.SetCursorPos.restype = wintypes.BOOL

user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.OpenClipboard.restype = wintypes.BOOL

user32.CloseClipboard.argtypes = []
user32.CloseClipboard.restype = wintypes.BOOL

user32.EmptyClipboard.argtypes = []
user32.EmptyClipboard.restype = wintypes.BOOL

user32.GetClipboardData.argtypes = [wintypes.UINT]
user32.GetClipboardData.restype = wintypes.HANDLE

user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE

# Configure kernel32 signatures
kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL

kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p

kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalUnlock.restype = wintypes.BOOL

kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE

kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL

kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL

kernel32.GetCurrentThreadId.argtypes = []
kernel32.GetCurrentThreadId.restype = wintypes.DWORD


# ── SendInput Structs ─────────────────────────────────────────────────────────

class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _anonymous_ = ("_union",)
    _fields_ = [
        ("type", wintypes.DWORD),
        ("_union", _INPUT_UNION),
    ]


user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT


# ── Virtual Key Tables & Extended Flags ───────────────────────────────────────

VK_MAP: dict[str, int] = {
    # Control keys
    "ENTER": 0x0D,
    "RETURN": 0x0D,
    "TAB": 0x09,
    "SPACE": 0x20,
    "BACKSPACE": 0x08,
    "BS": 0x08,
    "DELETE": 0x2E,
    "DEL": 0x2E,
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    # Navigation
    "UP": 0x26,
    "DOWN": 0x28,
    "LEFT": 0x25,
    "RIGHT": 0x27,
    "HOME": 0x24,
    "END": 0x23,
    "PGUP": 0x21,
    "PAGEUP": 0x21,
    "PGDN": 0x22,
    "PAGEDOWN": 0x22,
    "INSERT": 0x2D,
    "INS": 0x2D,
    # Modifiers
    "CTRL": 0x11,
    "CONTROL": 0x11,
    "ALT": 0x12,
    "MENU": 0x12,
    "SHIFT": 0x10,
    "WIN": 0x5B,
    "WINDOWS": 0x5B,
    # Function keys
    "F1": 0x70,
    "F2": 0x71,
    "F3": 0x72,
    "F4": 0x73,
    "F5": 0x74,
    "F6": 0x75,
    "F7": 0x76,
    "F8": 0x77,
    "F9": 0x78,
    "F10": 0x79,
    "F11": 0x7A,
    "F12": 0x7B,
}

EXTENDED_VKS: set[int] = {
    0x2E,  # VK_DELETE
    0x26,  # VK_UP
    0x28,  # VK_DOWN
    0x25,  # VK_LEFT
    0x27,  # VK_RIGHT
    0x24,  # VK_HOME
    0x23,  # VK_END
    0x21,  # VK_PRIOR (PgUp)
    0x22,  # VK_NEXT (PgDn)
    0x2D,  # VK_INSERT
    0x5B,  # VK_LWIN
    0x5C,  # VK_RWIN
}

MODIFIER_PREFIX_MAP: dict[str, int] = {
    "^": 0x11,  # Ctrl
    "!": 0x12,  # Alt
    "+": 0x10,  # Shift
    "#": 0x5B,  # Win
}


@dataclass(frozen=True)
class ShortcutStep:
    """Represents a single atomic keyboard shortcut execution step."""
    modifiers: list[int]
    base_vk: int
    is_extended: bool


def parse_single_shortcut(token: str) -> ShortcutStep:
    """Parses a single atomic shortcut token into modifier VKs and a base VK."""
    s = token.strip()
    if not s:
        raise ValueError("Empty shortcut token")

    # 1. Word-separated format (e.g. 'Ctrl+Shift+N', 'Alt+F4')
    if "+" in s and any(
        re.search(rf"\b{mod}\b", s, re.IGNORECASE)
        for mod in ["CTRL", "CONTROL", "ALT", "SHIFT", "WIN", "WINDOWS"]
    ):
        parts = [p.strip() for p in s.split("+")]
        modifiers: list[int] = []
        for p in parts[:-1]:
            up = p.upper()
            if up in ("CTRL", "CONTROL"):
                modifiers.append(0x11)
            elif up in ("ALT", "MENU"):
                modifiers.append(0x12)
            elif up == "SHIFT":
                modifiers.append(0x10)
            elif up in ("WIN", "WINDOWS"):
                modifiers.append(0x5B)
            else:
                raise ValueError(f"Unknown modifier: '{p}' in shortcut '{token}'")

        key_part = parts[-1].strip("{}")
        up_key = key_part.upper()
        if up_key in VK_MAP:
            base_vk = VK_MAP[up_key]
        elif len(key_part) == 1:
            base_vk = ord(key_part.upper())
        else:
            raise ValueError(f"Unknown key: '{key_part}' in shortcut '{token}'")

        return ShortcutStep(
            modifiers=modifiers,
            base_vk=base_vk,
            is_extended=(base_vk in EXTENDED_VKS),
        )

    # 2. AHK prefix format (e.g. '^n', '^+n', '!f', '!{F4}', '#h', '{Enter}')
    modifiers = []
    i = 0
    while i < len(s) and s[i] in MODIFIER_PREFIX_MAP:
        modifiers.append(MODIFIER_PREFIX_MAP[s[i]])
        i += 1

    rest = s[i:]
    if not rest:
        raise ValueError(f"No key specified after modifiers in shortcut '{token}'")

    if rest.startswith("{") and rest.endswith("}"):
        key_name = rest[1:-1].strip().upper()
        if key_name not in VK_MAP:
            raise ValueError(f"Unknown special key: '{rest}' in shortcut '{token}'")
        base_vk = VK_MAP[key_name]
    elif len(rest) == 1:
        base_vk = ord(rest.upper())
    else:
        up_rest = rest.upper()
        if up_rest in VK_MAP:
            base_vk = VK_MAP[up_rest]
        else:
            raise ValueError(f"Unknown key sequence: '{rest}' in shortcut '{token}'")

    return ShortcutStep(
        modifiers=modifiers,
        base_vk=base_vk,
        is_extended=(base_vk in EXTENDED_VKS),
    )


def parse_shortcut_sequence(shortcut: str) -> list[ShortcutStep]:
    """
    Parses a shortcut string (which may contain multiple consecutive AHK shortcuts like '^a^c')
    into a sequence of ShortcutStep objects.
    """
    s = shortcut.strip()
    if not s:
        return []

    # If it's a word-based shortcut like 'Ctrl+Shift+N', treat as single step
    if "+" in s and any(
        re.search(rf"\b{mod}\b", s, re.IGNORECASE)
        for mod in ["CTRL", "CONTROL", "ALT", "SHIFT", "WIN", "WINDOWS"]
    ):
        return [parse_single_shortcut(s)]

    # Match consecutive AHK tokens like '^a', '^c', '!f', '{Enter}', etc.
    token_pattern = re.compile(r"[\^!+#]*(?:\{[A-Za-z0-9_]+\}|[A-Za-z0-9])")
    matches = token_pattern.findall(s)
    if not matches:
        return [parse_single_shortcut(s)]

    return [parse_single_shortcut(m) for m in matches]


# ── Native Win32 Subsystem Implementations ────────────────────────────────────

class Win32WindowManager:
    """Handles Win32 window discovery, inspection, activation, and focus detection."""

    def get_foreground_hwnd(self) -> int:
        return int(user32.GetForegroundWindow())

    def get_window_title(self, hwnd: int) -> str:
        if not hwnd or not user32.IsWindow(hwnd):
            return ""
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value

    def get_window_exe_name(self, hwnd: int) -> str:
        if not hwnd or not user32.IsWindow(hwnd):
            return ""
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return ""

        h_proc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not h_proc:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(1024)
            if kernel32.QueryFullProcessImageNameW(h_proc, 0, buf, ctypes.byref(size)):
                return os.path.basename(buf.value)
            return ""
        finally:
            kernel32.CloseHandle(h_proc)

    def get_window_pid(self, hwnd: int) -> int:
        if not hwnd or not user32.IsWindow(hwnd):
            return 0
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return int(pid.value)

    def get_foreground_window_info(self) -> dict[str, Any] | None:
        hwnd = self.get_foreground_hwnd()
        if not hwnd:
            return None
        return {
            "hwnd": hwnd,
            "title": self.get_window_title(hwnd),
            "exe_name": self.get_window_exe_name(hwnd),
            "pid": self.get_window_pid(hwnd),
        }

    def window_matches(self, hwnd: int, target_identifier: str, target: AppTarget | None = None) -> bool:
        if not hwnd or not user32.IsWindow(hwnd):
            return False

        title = self.get_window_title(hwnd).lower()
        exe = self.get_window_exe_name(hwnd).lower()
        target_clean = target_identifier.strip().lower()

        # 1. Match against AppTarget if available
        if target:
            # Check binary names
            for b in target.binary_names:
                b_clean = b.lower()
                if not b_clean.endswith(".exe"):
                    b_clean = f"{b_clean}.exe"
                if exe == b_clean or b_clean in exe:
                    return True

            # Check window title match
            if target.window_title:
                wt = target.window_title.lower()
                if wt.startswith("ahk_exe "):
                    expected_exe = wt[8:].strip()
                    if not expected_exe.endswith(".exe"):
                        expected_exe = f"{expected_exe}.exe"
                    if exe == expected_exe:
                        return True
                elif wt in title:
                    return True

            # Check friendly name in title
            if target.friendly_name and target.friendly_name.lower() in title:
                return True

        # 2. Match against raw target identifier
        if target_clean in title:
            return True
        if target_clean == exe or f"{target_clean}.exe" == exe:
            return True

        return False

    def find_windows_for_target(self, target_identifier: str, target: AppTarget | None = None) -> list[int]:
        found_hwnds: list[int] = []

        def enum_proc(hwnd: int, lparam: int) -> bool:
            if user32.IsWindowVisible(hwnd):
                if self.window_matches(hwnd, target_identifier, target):
                    found_hwnds.append(hwnd)
            return True

        cb = WNDENUMPROC(enum_proc)
        user32.EnumWindows(cb, 0)
        return found_hwnds

    def activate_window(self, hwnd: int) -> bool:
        if not hwnd or not user32.IsWindow(hwnd):
            return False

        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        else:
            user32.ShowWindow(hwnd, SW_SHOW)

        # Attach thread input to bypass foreground lock if needed
        cur_thread = kernel32.GetCurrentThreadId()
        target_thread = user32.GetWindowThreadProcessId(hwnd, None)
        attached = False
        if cur_thread != target_thread:
            attached = bool(user32.AttachThreadInput(cur_thread, target_thread, True))

        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)

        if attached:
            user32.AttachThreadInput(cur_thread, target_thread, False)

        return True


class Win32ClipboardBackend:
    """Safe, retry-protected Win32 clipboard access."""

    def set_text(self, text: str, max_retries: int = 5, retry_delay: float = 0.05) -> bool:
        for attempt in range(max_retries):
            if user32.OpenClipboard(None):
                try:
                    user32.EmptyClipboard()
                    data = text.encode("utf-16le") + b"\x00\x00"
                    h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
                    if not h_mem:
                        return False
                    ptr = kernel32.GlobalLock(h_mem)
                    if not ptr:
                        return False
                    ctypes.memmove(ptr, data, len(data))
                    kernel32.GlobalUnlock(h_mem)
                    user32.SetClipboardData(CF_UNICODETEXT, h_mem)
                    return True
                finally:
                    user32.CloseClipboard()
            time.sleep(retry_delay)
        return False

    def get_text(self, max_retries: int = 5, retry_delay: float = 0.05) -> str:
        for attempt in range(max_retries):
            if user32.OpenClipboard(None):
                try:
                    h_mem = user32.GetClipboardData(CF_UNICODETEXT)
                    if not h_mem:
                        return ""
                    ptr = kernel32.GlobalLock(h_mem)
                    if not ptr:
                        return ""
                    text = ctypes.wstring_at(ptr)
                    kernel32.GlobalUnlock(h_mem)
                    return text
                finally:
                    user32.CloseClipboard()
            time.sleep(retry_delay)
        return ""


class Win32InputBackend:
    """Dispatches keyboard and mouse events using Windows SendInput."""

    def send_shortcut_step(self, step: ShortcutStep, key_delay: float = 0.02) -> None:
        inputs: list[INPUT] = []

        # 1. Modifiers down
        for mod in step.modifiers:
            inp = INPUT(type=INPUT_KEYBOARD)
            flags = KEYEVENTF_EXTENDEDKEY if mod in EXTENDED_VKS else 0
            inp.ki = KEYBDINPUT(wVk=mod, wScan=0, dwFlags=flags, time=0, dwExtraInfo=0)
            inputs.append(inp)

        # 2. Base key down
        inp = INPUT(type=INPUT_KEYBOARD)
        flags = KEYEVENTF_EXTENDEDKEY if step.is_extended else 0
        inp.ki = KEYBDINPUT(wVk=step.base_vk, wScan=0, dwFlags=flags, time=0, dwExtraInfo=0)
        inputs.append(inp)

        # 3. Base key up
        inp = INPUT(type=INPUT_KEYBOARD)
        flags = (KEYEVENTF_EXTENDEDKEY if step.is_extended else 0) | KEYEVENTF_KEYUP
        inp.ki = KEYBDINPUT(wVk=step.base_vk, wScan=0, dwFlags=flags, time=0, dwExtraInfo=0)
        inputs.append(inp)

        # 4. Modifiers up (in reverse order)
        for mod in reversed(step.modifiers):
            inp = INPUT(type=INPUT_KEYBOARD)
            flags = (KEYEVENTF_EXTENDEDKEY if mod in EXTENDED_VKS else 0) | KEYEVENTF_KEYUP
            inp.ki = KEYBDINPUT(wVk=mod, wScan=0, dwFlags=flags, time=0, dwExtraInfo=0)
            inputs.append(inp)

        arr = (INPUT * len(inputs))(*inputs)
        user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))
        time.sleep(key_delay)

    def send_unicode_text(self, text: str, char_delay: float = 0.01) -> None:
        if not text:
            return
        inputs: list[INPUT] = []
        for ch in text:
            # KeyDown
            inp_down = INPUT(type=INPUT_KEYBOARD)
            inp_down.ki = KEYBDINPUT(wVk=0, wScan=ord(ch), dwFlags=KEYEVENTF_UNICODE, time=0, dwExtraInfo=0)
            inputs.append(inp_down)
            # KeyUp
            inp_up = INPUT(type=INPUT_KEYBOARD)
            inp_up.ki = KEYBDINPUT(wVk=0, wScan=ord(ch), dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)
            inputs.append(inp_up)

        arr = (INPUT * len(inputs))(*inputs)
        user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))
        time.sleep(char_delay)

    def click_at(self, x: int, y: int, click_delay: float = 0.05) -> None:
        user32.SetCursorPos(int(x), int(y))
        time.sleep(0.02)
        inputs = (INPUT * 2)(
            INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=MOUSEEVENTF_LEFTDOWN, time=0, dwExtraInfo=0)),
            INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=MOUSEEVENTF_LEFTUP, time=0, dwExtraInfo=0)),
        )
        user32.SendInput(2, inputs, ctypes.sizeof(INPUT))
        time.sleep(click_delay)


# ── PythonDriver Core ─────────────────────────────────────────────────────────

def _error_result(message: str, duration_ms: int = 0) -> dict[str, Any]:
    return {
        "success": False,
        "output": "",
        "error": message,
        "duration_ms": duration_ms,
    }


def _success_result(output: str = "", duration_ms: int = 0) -> dict[str, Any]:
    return {
        "success": True,
        "output": output,
        "error": "",
        "duration_ms": duration_ms,
    }


class PythonDriver:
    """
    Pure Python automation engine implementing the actions from ahk_manifest.md.
    Provides strict foreground focus verification, fail-fast safety checks,
    and direct input simulation.
    """

    def __init__(
        self,
        locator: AppLocator | None = None,
        window_manager: Any | None = None,
        input_backend: Any | None = None,
        clipboard_backend: Any | None = None,
        focus_timeout: float = 3.0,
        launch_timeout: float = 8.0,
    ) -> None:
        self._locator = locator if locator is not None else AppLocator()
        self._win_mgr = window_manager if window_manager is not None else Win32WindowManager()
        self._input = input_backend if input_backend is not None else Win32InputBackend()
        self._clipboard = clipboard_backend if clipboard_backend is not None else Win32ClipboardBackend()
        self._focus_timeout = focus_timeout
        self._launch_timeout = launch_timeout

        self._active_target_app: str | None = None
        self._last_message: str = ""
        self._running: bool = False

    def start(self) -> None:
        """Initializes the Python driver."""
        self._running = True

    def stop(self) -> None:
        """Stops the driver and resets active context."""
        self._running = False
        self._active_target_app = None

    def reset_focus(self) -> None:
        """Resets active target app tracking."""
        self._active_target_app = None

    # ── Focus Verification & Safety Gate ──────────────────────────────────────

    def verify_focus(self, expected_target: str | None = None) -> tuple[bool, str]:
        """
        Strictly verifies that the current foreground window matches the expected target application.
        If expected_target is None, verifies that some top-level foreground window is currently active.
        """
        fg_info = self._win_mgr.get_foreground_window_info()
        if not fg_info or not fg_info.get("hwnd"):
            return False, "No foreground window is currently active (desktop may be locked or transitioning)."

        hwnd = fg_info["hwnd"]
        title = fg_info.get("title", "")
        exe = fg_info.get("exe_name", "")

        target_name = expected_target or self._active_target_app
        if not target_name:
            # No specific target expected, but a window is active
            return True, f"Active window: '{title}' ({exe})"

        target = self._locator.find_target(target_name)
        if self._win_mgr.window_matches(hwnd, target_name, target):
            return True, f"Verified focus on '{target_name}' (Title: '{title}', Exe: '{exe}')"

        return False, (
            f"Focus verification failed: Target application '{target_name}' is not the active "
            f"foreground window. Active window is '{title}' (process: '{exe}'). "
            f"Aborting action to prevent unintended input."
        )

    def _wait_for_focus(self, target_name: str, timeout: float) -> bool:
        """Polls until the foreground window strictly matches target_name or timeout expires."""
        start = time.monotonic()
        target = self._locator.find_target(target_name)
        while time.monotonic() - start < timeout:
            fg_info = self._win_mgr.get_foreground_window_info()
            if fg_info and fg_info.get("hwnd"):
                if self._win_mgr.window_matches(fg_info["hwnd"], target_name, target):
                    return True
            time.sleep(0.05)
        return False

    # ── Action Implementations ────────────────────────────────────────────────

    def focus_app(
        self,
        target_app: str,
        target_exec: str | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """
        Brings the target app window to the foreground, launching it if necessary.
        Strictly verifies foreground activation before returning.
        """
        t_start = time.monotonic()
        if not target_app:
            return _error_result("FocusApp requires a non-empty 'target_app' argument.")

        effective_timeout = timeout if timeout is not None else self._focus_timeout
        target = self._locator.find_target(target_app)

        # 1. Check if an active foreground window already matches
        fg_info = self._win_mgr.get_foreground_window_info()
        if fg_info and fg_info.get("hwnd") and self._win_mgr.window_matches(fg_info["hwnd"], target_app, target):
            self._active_target_app = target_app
            duration = int((time.monotonic() - t_start) * 1000)
            return _success_result(f"Already focused on '{target_app}' (Title: '{fg_info['title']}')", duration)

        # 2. Check if a window already exists on the system
        existing_windows = self._win_mgr.find_windows_for_target(target_app, target)
        if existing_windows:
            hwnd = existing_windows[0]
            self._win_mgr.activate_window(hwnd)
            verified = self._wait_for_focus(target_app, effective_timeout)
            duration = int((time.monotonic() - t_start) * 1000)
            if verified:
                self._active_target_app = target_app
                title = self._win_mgr.get_window_title(hwnd)
                return _success_result(f"Focused '{target_app}' (Title: '{title}')", duration)
            else:
                self._active_target_app = None
                return _error_result(
                    f"Failed to activate existing window for '{target_app}': focus verification timed out.",
                    duration,
                )

        # 3. Window does not exist — resolve executable and launch
        if not target_exec:
            target_exec = self._locator.locate(target_app)

        if not target_exec:
            duration = int((time.monotonic() - t_start) * 1000)
            return _error_result(
                f"Application '{target_app}' is not installed or could not be found on your system.",
                duration,
            )

        try:
            # Launch target executable
            if target_exec.startswith("explorer.exe shell:AppsFolder\\"):
                subprocess.Popen(target_exec, shell=True)
            else:
                subprocess.Popen([target_exec], shell=False)
        except OSError as exc:
            duration = int((time.monotonic() - t_start) * 1000)
            return _error_result(f"Could not launch '{target_exec}': {exc}", duration)

        # 4. Wait for newly launched window to appear and become foreground active
        launch_to = timeout if timeout is not None else self._launch_timeout
        verified = self._wait_for_focus(target_app, launch_to)
        duration = int((time.monotonic() - t_start) * 1000)
        if verified:
            self._active_target_app = target_app
            return _success_result(f"Launched and focused '{target_app}'", duration)

        self._active_target_app = None
        return _error_result(
            f"Application '{target_app}' was launched but window focus verification timed out after {launch_to}s.",
            duration,
        )

    def send_shortcut(self, shortcut: str, target_app: str | None = None) -> dict[str, Any]:
        """Sends a keyboard shortcut after verifying window focus."""
        t_start = time.monotonic()
        if not shortcut:
            return _error_result("SendShortcut requires a shortcut argument.")

        # Safety gate: verify focus
        expected = target_app or self._active_target_app
        ok, msg = self.verify_focus(expected)
        if not ok:
            return _error_result(msg, int((time.monotonic() - t_start) * 1000))

        try:
            steps = parse_shortcut_sequence(shortcut)
        except ValueError as exc:
            return _error_result(f"Invalid shortcut syntax '{shortcut}': {exc}", int((time.monotonic() - t_start) * 1000))

        for step in steps:
            self._input.send_shortcut_step(step)

        duration = int((time.monotonic() - t_start) * 1000)
        return _success_result(f"Sent shortcut '{shortcut}'", duration)

    def type_text(self, text: str, target_app: str | None = None) -> dict[str, Any]:
        """Types literal text into the active window without treating modifiers as special characters."""
        t_start = time.monotonic()
        # Safety gate: verify focus
        expected = target_app or self._active_target_app
        ok, msg = self.verify_focus(expected)
        if not ok:
            return _error_result(msg, int((time.monotonic() - t_start) * 1000))

        self._input.send_unicode_text(text)
        duration = int((time.monotonic() - t_start) * 1000)
        return _success_result(f"Typed {len(text)} characters", duration)

    def copy_to_clipboard(self, data: str) -> dict[str, Any]:
        """Copies the given string data to the system clipboard."""
        t_start = time.monotonic()
        success = self._clipboard.set_text(data)
        duration = int((time.monotonic() - t_start) * 1000)
        if success:
            return _success_result(f"Copied {len(data)} characters to clipboard", duration)
        return _error_result("Failed to write to Windows clipboard (clipboard may be locked).", duration)

    def paste(self, target_app: str | None = None) -> dict[str, Any]:
        """Pastes current clipboard content into the focused window via Ctrl+V."""
        return self.send_shortcut("^v", target_app=target_app)

    def click_at(self, x: Any, y: Any, target_app: str | None = None) -> dict[str, Any]:
        """Clicks at screen coordinates (x, y) after verifying window focus."""
        t_start = time.monotonic()
        try:
            ix, iy = int(x), int(y)
        except (ValueError, TypeError):
            return _error_result(f"ClickAt requires integer coordinates (got x={x}, y={y}).")

        # Safety gate: verify focus
        expected = target_app or self._active_target_app
        ok, msg = self.verify_focus(expected)
        if not ok:
            return _error_result(msg, int((time.monotonic() - t_start) * 1000))

        self._input.click_at(ix, iy)
        duration = int((time.monotonic() - t_start) * 1000)
        return _success_result(f"Clicked at ({ix}, {iy})", duration)

    def toggle_voice_typing(self, target_app: str | None = None) -> dict[str, Any]:
        """Toggles Windows Voice Typing via Win + H."""
        return self.send_shortcut("#h", target_app=target_app)

    def show_message(self, msg: str) -> dict[str, Any]:
        """Displays / logs a status message."""
        t_start = time.monotonic()
        self._last_message = msg
        logger.info("Automation ShowMessage: %s", msg)
        return _success_result(f"Message: {msg}", int((time.monotonic() - t_start) * 1000))

    def clear_message(self) -> dict[str, Any]:
        """Clears the active message."""
        t_start = time.monotonic()
        self._last_message = ""
        return _success_result("Message cleared", int((time.monotonic() - t_start) * 1000))

    def clear_text_field(self, target_app: str | None = None) -> dict[str, Any]:
        """Selects all and clears the active text field while preserving previous clipboard contents."""
        t_start = time.monotonic()
        expected = target_app or self._active_target_app
        ok, msg = self.verify_focus(expected)
        if not ok:
            return _error_result(msg, int((time.monotonic() - t_start) * 1000))

        old_clip = self._clipboard.get_text()
        self._clipboard.set_text("")

        # Select all and copy
        self.send_shortcut("^a", target_app=expected)
        time.sleep(0.05)
        self.send_shortcut("^c", target_app=expected)
        time.sleep(0.05)

        copied = self._clipboard.get_text()
        if copied and copied.strip():
            self.send_shortcut("{Backspace}", target_app=expected)
        else:
            self.send_shortcut("{Right}", target_app=expected)

        # Restore previous clipboard content
        time.sleep(0.05)
        self._clipboard.set_text(old_clip)

        duration = int((time.monotonic() - t_start) * 1000)
        return _success_result("Cleared text field", duration)

    # ── Universal Dispatch Interface ──────────────────────────────────────────

    def call(
        self,
        action_name: str,
        args: list[str] | None = None,
        target_app: str | None = None,
        target_exec: str | None = None,
    ) -> dict[str, Any]:
        """
        Dispatches an action by name matching the AHKBridge call signature.
        Never raises exceptions; all failures are returned as structured error results.
        """
        t_start = time.monotonic()
        args = args if args is not None else []

        action_dispatch: dict[str, Callable[[], dict[str, Any]]] = {
            "FocusApp": lambda: self.focus_app(
                target_app=target_app or (args[0] if args else ""),
                target_exec=target_exec,
            ),
            "SendShortcut": lambda: self.send_shortcut(
                shortcut=args[0] if args else "",
                target_app=target_app,
            ),
            "TypeText": lambda: self.type_text(
                text=args[0] if args else "",
                target_app=target_app,
            ),
            "CopyToClipboard": lambda: self.copy_to_clipboard(
                data=args[0] if args else "",
            ),
            "Paste": lambda: self.paste(
                target_app=target_app,
            ),
            "ClickAt": lambda: self.click_at(
                x=args[0] if len(args) > 0 else 0,
                y=args[1] if len(args) > 1 else 0,
                target_app=target_app,
            ),
            "ShowMessage": lambda: self.show_message(
                msg=args[0] if args else "",
            ),
            "ClearMessage": lambda: self.clear_message(),
            "ClearTextField": lambda: self.clear_text_field(
                target_app=target_app,
            ),
            "ToggleVoiceTyping": lambda: self.toggle_voice_typing(
                target_app=target_app,
            ),
        }

        if action_name not in action_dispatch:
            return _error_result(
                f"Unknown action: {action_name}",
                int((time.monotonic() - t_start) * 1000),
            )

        try:
            return action_dispatch[action_name]()
        except Exception as exc:
            logger.exception("Error executing action '%s'", action_name)
            return _error_result(
                f"Execution error in '{action_name}': {exc}",
                int((time.monotonic() - t_start) * 1000),
            )
