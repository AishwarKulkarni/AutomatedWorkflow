"""Client-side safety primitives ported from Freefall (`safety.rs`, `killswitch.py`, `acting.py`, `hooks.rs`, `interrupt_win.py`).

Includes:
- `KillSwitch`: Esc pressed twice within 1.0 s stops everything.
- `InputArbiter`: User key/click/scroll/3-moves interrupts active automation (ignores `OUR_TAG`).
- `ActingLock`: Single-instance exclusive lock (`msvcrt.locking` on Windows).
- `InputMonitor`: Listen-only `WH_KEYBOARD_LL` + `WH_MOUSE_LL` thread with fail-safe loss detection.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import logging
import os
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Callable, Iterator

from automation.win32 import OUR_TAG

try:
    import msvcrt
except ImportError:  # pragma: no cover
    msvcrt = None  # type: ignore

logger = logging.getLogger(__name__)

_WH_KEYBOARD_LL = 13
_WH_MOUSE_LL = 14
_WM_QUIT = 0x0012
_WM_KEYDOWN = 0x0100
_WM_KEYUP = 0x0101
_WM_SYSKEYDOWN = 0x0104
_WM_SYSKEYUP = 0x0105
_WM_MOUSEMOVE = 0x0200
_WM_LBUTTONDOWN = 0x0201
_WM_LBUTTONUP = 0x0202
_WM_RBUTTONDOWN = 0x0204
_WM_RBUTTONUP = 0x0205
_WM_MBUTTONDOWN = 0x0207
_WM_MBUTTONUP = 0x0208
_WM_MOUSEWHEEL = 0x020A
_WM_XBUTTONDOWN = 0x020B
_WM_XBUTTONUP = 0x020C
_WM_MOUSEHWHEEL = 0x020E
_VK_ESCAPE = 0x1B

_ACTING_RETRY_S = 0.2
_ACTING_RETRY_STEP_S = 0.01


class Decision(str, Enum):
    IGNORE = "ignore"
    INTERRUPT = "interrupt"
    KILL_ALL = "kill_all"


@dataclass(frozen=True)
class UserEvent:
    kind: str  # key_down, key_up, mouse_down, mouse_up, mouse_move, scroll
    tag: int
    t: float
    escape: bool = False


class KillSwitch:
    """Esc pressed twice within `window_s` stops the active automation turn."""

    def __init__(self, window_s: float = 1.0) -> None:
        self.window_s = window_s
        self._last_esc: float | None = None
        self._stopped = threading.Event()
        self.reason: str | None = None

    def on_escape(self, t: float) -> bool:
        if self._last_esc is not None and 0.0 <= t - self._last_esc <= self.window_s:
            self.trigger("Esc pressed twice")
            self._last_esc = None
            return True
        self._last_esc = t
        return False

    def trigger(self, reason: str) -> None:
        if not self._stopped.is_set():
            self.reason = reason
            self._stopped.set()

    def reset(self) -> None:
        self.reason = None
        self._last_esc = None
        self._stopped.clear()

    @property
    def stopped(self) -> bool:
        return self._stopped.is_set()


class InputArbiter:
    """Arbitrates user input vs. Notch's tagged automation events (`safety.rs`)."""

    def __init__(self, kill_window_s: float = 1.0) -> None:
        self.kill = KillSwitch(window_s=kill_window_s)
        self._moves: list[float] = []

    def reset(self) -> None:
        self.kill.reset()
        self._moves.clear()

    def observe(self, event: UserEvent, agent_busy: bool) -> Decision:
        if event.tag == OUR_TAG:
            return Decision.IGNORE
        if event.kind == "key_down" and event.escape:
            if self.kill.on_escape(event.t):
                return Decision.KILL_ALL
            return Decision.INTERRUPT if agent_busy else Decision.IGNORE
        if not agent_busy:
            return Decision.IGNORE
        if event.kind in ("key_down", "mouse_down", "scroll"):
            return Decision.INTERRUPT
        if event.kind == "mouse_move":
            self._moves = [ts for ts in self._moves if event.t - ts <= 0.25]
            self._moves.append(event.t)
            if len(self._moves) >= 3:
                return Decision.INTERRUPT
        return Decision.IGNORE


def parse_keyboard_hook(wparam: int, vk: int, extra: int, t: float) -> UserEvent | None:
    if wparam in (_WM_KEYDOWN, _WM_SYSKEYDOWN):
        return UserEvent(kind="key_down", tag=int(extra), t=t, escape=(vk == _VK_ESCAPE))
    if wparam in (_WM_KEYUP, _WM_SYSKEYUP):
        return UserEvent(kind="key_up", tag=int(extra), t=t, escape=(vk == _VK_ESCAPE))
    return None


def parse_mouse_hook(wparam: int, extra: int, t: float) -> UserEvent | None:
    if wparam == _WM_MOUSEMOVE:
        return UserEvent(kind="mouse_move", tag=int(extra), t=t)
    if wparam in (_WM_LBUTTONDOWN, _WM_RBUTTONDOWN, _WM_MBUTTONDOWN, _WM_XBUTTONDOWN):
        return UserEvent(kind="mouse_down", tag=int(extra), t=t)
    if wparam in (_WM_LBUTTONUP, _WM_RBUTTONUP, _WM_MBUTTONUP, _WM_XBUTTONUP):
        return UserEvent(kind="mouse_up", tag=int(extra), t=t)
    if wparam in (_WM_MOUSEWHEEL, _WM_MOUSEHWHEEL):
        return UserEvent(kind="scroll", tag=int(extra), t=t)
    return None


def counts_as_user_input(event: UserEvent) -> bool:
    """True for real user press/scroll events that interrupt Drive-mode typing."""
    return event.tag != OUR_TAG and event.kind in ("key_down", "mouse_down", "scroll")


class AgentActingError(RuntimeError):
    """Raised when another automation run already holds the acting lock."""


def default_lock_path() -> Path:
    return Path.home() / ".notch" / "acting.lock"


@contextmanager
def acting_lock(path: Path | None = None) -> Iterator[None]:
    """Exclusive per-user acting lock (`msvcrt.locking` on Windows; Freefall `acting.py`)."""
    lock_file = path or default_lock_path()
    try:
        lock_file.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(lock_file, os.O_CREAT | os.O_RDWR, 0o600)
    except OSError as exc:
        raise AgentActingError(f"Cannot create acting lock ({exc}); refusing to act.") from exc
    locked = False
    try:
        if msvcrt is not None:
            deadline = time.monotonic() + _ACTING_RETRY_S
            while True:
                os.lseek(fd, 0, os.SEEK_SET)
                try:
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    locked = True
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise AgentActingError(
                            "Another Notch automation run is currently acting. Stop it first (Esc twice)."
                        ) from None
                    time.sleep(_ACTING_RETRY_STEP_S)
        yield
    finally:
        if locked and msvcrt is not None:
            try:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        os.close(fd)


class _KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", wintypes.POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


_HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)


class InputMonitor:
    """Dedicated listen-only Win32 low-level hook thread (`WH_KEYBOARD_LL` + `WH_MOUSE_LL`).

    Always forwards events via `CallNextHookEx`. Tracks user press/scroll count
    for Drive-mode `TypingWatch` and triggers `on_kill` on Esc twice or hook loss.
    """

    def __init__(
        self,
        on_kill: Callable[[str], None] | None = None,
        on_interrupt: Callable[[], None] | None = None,
        is_busy_fn: Callable[[], bool] | None = None,
    ) -> None:
        self.arbiter = InputArbiter()
        self._on_kill = on_kill
        self._on_interrupt = on_interrupt
        self._is_busy_fn = is_busy_fn or (lambda: False)
        self._lock = threading.Lock()
        self._user_input_count = 0
        self._hooks_lost = False
        self._stopping = False
        self._ready = threading.Event()
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self.error: str | None = None

    def user_input_count(self) -> int:
        """Monotonic count of user press/scroll events, or -1 if hooks were lost."""
        with self._lock:
            return -1 if self._hooks_lost else self._user_input_count

    @property
    def hooks_lost(self) -> bool:
        with self._lock:
            return self._hooks_lost

    def reset_kill(self) -> None:
        self.arbiter.reset()

    def handle_event(self, event: UserEvent) -> Decision:
        if counts_as_user_input(event):
            with self._lock:
                self._user_input_count += 1
        decision = self.arbiter.observe(event, agent_busy=bool(self._is_busy_fn()))
        if decision == Decision.KILL_ALL and self._on_kill is not None:
            self._on_kill(self.arbiter.kill.reason or "Esc pressed twice")
        elif decision == Decision.INTERRUPT and self._on_interrupt is not None:
            self._on_interrupt()
        return decision

    def start(self, timeout: float = 1.0) -> bool:
        if sys.platform != "win32":
            return False
        if self._thread is not None and self._thread.is_alive():
            return True
        self._stopping = False
        self._ready.clear()
        self.error = None
        with self._lock:
            self._hooks_lost = False
        self._thread = threading.Thread(target=self._run_loop, name="NotchInputMonitor", daemon=True)
        self._thread.start()
        return self._ready.wait(timeout=timeout) and self.error is None

    def stop(self, timeout: float = 1.0) -> bool:
        self._stopping = True
        tid = self._thread_id
        thread = self._thread
        if sys.platform == "win32" and tid:
            try:
                user32 = ctypes.WinDLL("user32", use_last_error=True)
                user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
                user32.PostThreadMessageW.restype = wintypes.BOOL
                user32.PostThreadMessageW(int(tid), _WM_QUIT, 0, 0)
            except Exception:
                pass
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=timeout)
            if thread.is_alive():
                with self._lock:
                    self._hooks_lost = True
                return False
        self._thread = None
        self._thread_id = None
        return True

    def _run_loop(self) -> None:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        user32.SetWindowsHookExW.argtypes = [ctypes.c_int, _HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
        user32.SetWindowsHookExW.restype = wintypes.HANDLE
        user32.UnhookWindowsHookEx.argtypes = [wintypes.HANDLE]
        user32.UnhookWindowsHookEx.restype = wintypes.BOOL
        user32.CallNextHookEx.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        user32.CallNextHookEx.restype = ctypes.c_ssize_t
        user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        user32.GetMessageW.restype = ctypes.c_int
        user32.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
        user32.PeekMessageW.restype = wintypes.BOOL
        kernel32.GetCurrentThreadId.argtypes = []
        kernel32.GetCurrentThreadId.restype = wintypes.DWORD
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wintypes.HANDLE

        msg = wintypes.MSG()
        # Create message queue before another thread can post WM_QUIT.
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)

        def _kb_proc(n_code: int, wparam: int, lparam: int) -> int:
            if n_code >= 0:
                try:
                    info = _KBDLLHOOKSTRUCT.from_address(int(lparam))
                    ev = parse_keyboard_hook(int(wparam), int(info.vkCode), int(info.dwExtraInfo), time.monotonic())
                    if ev is not None:
                        self.handle_event(ev)
                except Exception:
                    pass
            return int(user32.CallNextHookEx(None, n_code, wparam, lparam))

        def _mouse_proc(n_code: int, wparam: int, lparam: int) -> int:
            if n_code >= 0:
                try:
                    info = _MSLLHOOKSTRUCT.from_address(int(lparam))
                    ev = parse_mouse_hook(int(wparam), int(info.dwExtraInfo), time.monotonic())
                    if ev is not None:
                        self.handle_event(ev)
                except Exception:
                    pass
            return int(user32.CallNextHookEx(None, n_code, wparam, lparam))

        kb_ref = _HOOKPROC(_kb_proc)
        mouse_ref = _HOOKPROC(_mouse_proc)
        hmod = kernel32.GetModuleHandleW(None)
        h_kb = user32.SetWindowsHookExW(_WH_KEYBOARD_LL, kb_ref, hmod, 0)
        if not h_kb:
            self.error = f"Failed to install keyboard hook (error {ctypes.get_last_error()})"
            self._ready.set()
            return
        h_mouse = user32.SetWindowsHookExW(_WH_MOUSE_LL, mouse_ref, hmod, 0)
        if not h_mouse:
            err = ctypes.get_last_error()
            user32.UnhookWindowsHookEx(h_kb)
            self.error = f"Failed to install mouse hook (error {err})"
            self._ready.set()
            return

        self._thread_id = int(kernel32.GetCurrentThreadId())
        self._ready.set()
        lost = False
        try:
            while not self._stopping:
                ret = int(user32.GetMessageW(ctypes.byref(msg), None, 0, 0))
                if ret == -1:
                    lost = True
                    break
                if ret == 0:
                    if not self._stopping:
                        lost = True
                    break
        finally:
            user32.UnhookWindowsHookEx(h_kb)
            user32.UnhookWindowsHookEx(h_mouse)
            self._thread_id = None
            if lost:
                with self._lock:
                    self._hooks_lost = True
                self.arbiter.kill.trigger("Input hooks lost")
                if self._on_kill is not None:
                    self._on_kill("Input hooks lost")
