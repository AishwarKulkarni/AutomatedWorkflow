"""Global Windows low-level keyboard hook (WH_KEYBOARD_LL) and pure HotkeyMatcher."""

from __future__ import annotations

import ctypes
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable

LLKHF_INJECTED = 0x10
WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_QUIT = 0x0012

# Canonical Win32 virtual key codes used by Notch hotkeys
VK_BACK = 0x08
VK_TAB = 0x09
VK_RETURN = 0x0D
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_ESCAPE = 0x1B
VK_SPACE = 0x20
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
VK_RMENU = 0xA5
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_OEM_3 = 0xC0  # ` / ~ on US layout

_KEY_TO_VK: dict[str, int] = {
    "`": VK_OEM_3,
    "backtick": VK_OEM_3,
    "grave": VK_OEM_3,
    "space": VK_SPACE,
    "esc": VK_ESCAPE,
    "escape": VK_ESCAPE,
    "enter": VK_RETURN,
    "return": VK_RETURN,
    "tab": VK_TAB,
    "backspace": VK_BACK,
}
for _ch in "abcdefghijklmnopqrstuvwxyz":
    _KEY_TO_VK[_ch] = ord(_ch.upper())
for _d in "0123456789":
    _KEY_TO_VK[_d] = ord(_d)
for _n in range(1, 13):
    _KEY_TO_VK[f"f{_n}"] = 0x70 + (_n - 1)

_MOD_ALIASES: dict[str, str] = {
    "ctrl": "ctrl",
    "control": "ctrl",
    "alt": "alt",
    "menu": "alt",
    "shift": "shift",
    "win": "win",
    "meta": "win",
    "super": "win",
}

DEFAULT_HOTKEYS: dict[str, str] = {
    "voice": "`",
    "toggle": "Ctrl+Space",
    "stop": "Esc",
    "approve": "Ctrl+Shift+Enter",
}


@dataclass(frozen=True)
class HotkeySpec:
    """Normalized hotkey chord."""

    modifiers: frozenset[str]
    vk: int
    raw: str

    def matches(self, vk: int, active_mods: frozenset[str]) -> bool:
        return self.vk == vk and self.modifiers == active_mods


def parse_hotkey(spec: str) -> HotkeySpec:
    """Parse canonical chord like 'Ctrl+Space', 'Alt+`', or bare '`'."""
    cleaned = spec.strip()
    if cleaned == "`":
        return HotkeySpec(modifiers=frozenset(), vk=VK_OEM_3, raw="`")
    if not cleaned:
        raise ValueError("Hotkey cannot be empty")

    parts = [p.strip() for p in cleaned.split("+") if p.strip()]
    if not parts:
        raise ValueError(f"Invalid hotkey: {spec!r}")

    mods: set[str] = set()
    for token in parts[:-1]:
        mod = _MOD_ALIASES.get(token.lower())
        if mod is None:
            raise ValueError(f"Unknown modifier {token!r} in {spec!r}")
        mods.add(mod)

    key_token = parts[-1]
    vk = _KEY_TO_VK.get(key_token.lower())
    if vk is None:
        raise ValueError(f"Unknown key {key_token!r} in {spec!r}")

    canonical_parts = [m.capitalize() for m in ("ctrl", "alt", "shift", "win") if m in mods]
    display_key = "`" if key_token == "`" else key_token.capitalize() if len(key_token) > 1 else key_token.upper()
    canonical_parts.append(display_key)
    return HotkeySpec(modifiers=frozenset(mods), vk=vk, raw="+".join(canonical_parts))


@dataclass(frozen=True)
class HotkeyDecision:
    """Result of evaluating a single keydown event."""

    action: str | None = None  # "voice" | "toggle" | "stop" | "approve" | None
    suppress: bool = False


class HotkeyMatcher:
    """Pure, thread-safe hotkey matcher testable without Win32 hooks."""

    def __init__(self, bindings: dict[str, str] | None = None) -> None:
        merged = dict(DEFAULT_HOTKEYS)
        if bindings:
            merged.update(bindings)
        self._lock = threading.Lock()
        self._paused = False
        self._bindings: dict[str, HotkeySpec] = {}
        self.update_bindings(merged)

    @property
    def paused(self) -> bool:
        with self._lock:
            return self._paused

    def set_paused(self, paused: bool) -> None:
        with self._lock:
            self._paused = bool(paused)

    def update_bindings(self, bindings: dict[str, str]) -> None:
        parsed: dict[str, HotkeySpec] = {}
        for name, spec in bindings.items():
            if name in DEFAULT_HOTKEYS and spec:
                parsed[name] = parse_hotkey(spec)
        with self._lock:
            for name, hk in parsed.items():
                self._bindings[name] = hk

    def current_bindings(self) -> dict[str, str]:
        with self._lock:
            return {name: spec.raw for name, spec in self._bindings.items()}

    def handle_keydown(
        self,
        vk: int,
        active_mods: frozenset[str],
        *,
        injected: bool = False,
        approval_open: bool = False,
    ) -> HotkeyDecision:
        """Evaluate one keydown event; never swallows injected or paused keys."""
        if injected:
            return HotkeyDecision()
        with self._lock:
            if self._paused:
                return HotkeyDecision()
            bindings = dict(self._bindings)

        # Check approval shortcut first when Approval Sheet is open
        approve = bindings.get("approve")
        if approval_open and approve is not None and approve.matches(vk, active_mods):
            return HotkeyDecision(action="approve", suppress=True)

        voice = bindings.get("voice")
        if voice is not None and voice.matches(vk, active_mods):
            # Suppress configured voice trigger (including bare `) so text fields never receive it
            return HotkeyDecision(action="voice", suppress=True)

        toggle = bindings.get("toggle")
        if toggle is not None and toggle.matches(vk, active_mods):
            return HotkeyDecision(action="toggle", suppress=True)

        stop = bindings.get("stop")
        if stop is not None and stop.matches(vk, active_mods):
            # Allow Esc to pass through to normal apps only when nothing in Notch needs it
            return HotkeyDecision(action="stop", suppress=False)

        return HotkeyDecision()


class EscCoordinator:
    """Implements Esc rule: stop active task first; collapse on second press within 1 s."""

    def __init__(self, double_press_window_s: float = 1.0, clock: Callable[[], float] | None = None) -> None:
        self._window = double_press_window_s
        self._clock = clock or time.monotonic
        self._last_stop_at: float | None = None

    def handle_escape(self, *, task_active: bool, listening: bool, expanded: bool) -> str:
        """Return 'stop' | 'collapse' | 'ignore'."""
        now = self._clock()
        if task_active or listening:
            self._last_stop_at = now
            return "stop"
        if expanded:
            if self._last_stop_at is None or (now - self._last_stop_at) <= self._window:
                self._last_stop_at = None
                return "collapse"
            self._last_stop_at = None
            return "collapse"
        return "ignore"

    def reset(self) -> None:
        self._last_stop_at = None


class _KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", ctypes.c_uint32),
        ("scanCode", ctypes.c_uint32),
        ("flags", ctypes.c_uint32),
        ("time", ctypes.c_uint32),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class GlobalHotkeyHook:
    """Windows WH_KEYBOARD_LL hook running on its own message-loop thread."""

    def __init__(
        self,
        matcher: HotkeyMatcher,
        on_action: Callable[[str], None],
        *,
        is_approval_open: Callable[[], bool] | None = None,
    ) -> None:
        self.matcher = matcher
        self._on_action = on_action
        self._is_approval_open = is_approval_open or (lambda: False)
        self._thread: threading.Thread | None = None
        self._thread_id: int = 0
        self._hook_handle = None
        self._callback_ref = None
        self._running = False
        self._started_evt = threading.Event()
        self.last_error: str | None = None

    def start(self) -> bool:
        """Install hook on a dedicated thread; returns False off-Windows."""
        if sys.platform != "win32":
            return False
        if self._running:
            return True
        self._started_evt.clear()
        self._running = True
        self._thread = threading.Thread(target=self._run_loop, name="NotchHotkeyHook", daemon=True)
        self._thread.start()
        self._started_evt.wait(timeout=1.5)
        return bool(self._hook_handle)

    def stop(self) -> None:
        self._running = False
        if sys.platform == "win32" and self._thread_id:
            try:
                ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            except Exception:
                pass
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None
        self._hook_handle = None
        self._callback_ref = None
        self._thread_id = 0

    def _active_modifiers(self, tracked: set[str] | None = None) -> frozenset[str]:
        user32 = ctypes.windll.user32
        mods: set[str] = set(tracked or ())
        if (user32.GetAsyncKeyState(VK_CONTROL) & 0x8000) or (user32.GetAsyncKeyState(VK_LCONTROL) & 0x8000) or (user32.GetAsyncKeyState(VK_RCONTROL) & 0x8000):
            mods.add("ctrl")
        if (user32.GetAsyncKeyState(VK_MENU) & 0x8000) or (user32.GetAsyncKeyState(VK_LMENU) & 0x8000) or (user32.GetAsyncKeyState(VK_RMENU) & 0x8000):
            mods.add("alt")
        if (user32.GetAsyncKeyState(VK_SHIFT) & 0x8000) or (user32.GetAsyncKeyState(VK_LSHIFT) & 0x8000) or (user32.GetAsyncKeyState(VK_RSHIFT) & 0x8000):
            mods.add("shift")
        if (user32.GetAsyncKeyState(VK_LWIN) & 0x8000) or (user32.GetAsyncKeyState(VK_RWIN) & 0x8000):
            mods.add("win")
        return frozenset(mods)

    def _run_loop(self) -> None:
        import ctypes.wintypes as wt

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._thread_id = kernel32.GetCurrentThreadId()

        lresult_t = ctypes.c_ssize_t
        hook_proc_t = ctypes.WINFUNCTYPE(lresult_t, ctypes.c_int, wt.WPARAM, wt.LPARAM)

        # Declare explicit 64-bit-safe Win32 signatures so HHOOK/HMODULE/LPARAM never truncate.
        user32.SetWindowsHookExW.argtypes = [ctypes.c_int, hook_proc_t, wt.HINSTANCE, wt.DWORD]
        user32.SetWindowsHookExW.restype = wt.HHOOK
        user32.CallNextHookEx.argtypes = [wt.HHOOK, ctypes.c_int, wt.WPARAM, wt.LPARAM]
        user32.CallNextHookEx.restype = lresult_t
        user32.UnhookWindowsHookEx.argtypes = [wt.HHOOK]
        user32.UnhookWindowsHookEx.restype = wt.BOOL

        mod_vk_map: dict[int, str] = {
            VK_CONTROL: "ctrl",
            VK_LCONTROL: "ctrl",
            VK_RCONTROL: "ctrl",
            VK_MENU: "alt",
            VK_LMENU: "alt",
            VK_RMENU: "alt",
            VK_SHIFT: "shift",
            VK_LSHIFT: "shift",
            VK_RSHIFT: "shift",
            VK_LWIN: "win",
            VK_RWIN: "win",
        }
        held_mods: set[str] = set()

        def proc(n_code: int, w_param: int, l_param: int) -> int:
            if n_code >= 0:
                try:
                    info = ctypes.cast(l_param, ctypes.POINTER(_KBDLLHOOKSTRUCT)).contents
                    vk = int(info.vkCode)
                    mod_name = mod_vk_map.get(vk)
                    if w_param in (WM_KEYUP, WM_SYSKEYUP):
                        if mod_name is not None:
                            held_mods.discard(mod_name)
                    elif w_param in (WM_KEYDOWN, WM_SYSKEYDOWN):
                        if mod_name is not None:
                            held_mods.add(mod_name)
                        else:
                            injected = bool(info.flags & LLKHF_INJECTED)
                            mods = self._active_modifiers(held_mods)
                            decision = self.matcher.handle_keydown(
                                vk,
                                mods,
                                injected=injected,
                                approval_open=bool(self._is_approval_open()),
                            )
                            if decision.action is not None:
                                self._on_action(decision.action)
                            if decision.suppress:
                                return 1
                except Exception:
                    # Never let Python exceptions escape a Win32 low-level hook.
                    pass
            return int(user32.CallNextHookEx(self._hook_handle, n_code, w_param, l_param))

        self._callback_ref = hook_proc_t(proc)
        # WH_KEYBOARD_LL accepts hMod=None on Windows (avoids 64-bit GetModuleHandleW truncation).
        self._hook_handle = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._callback_ref, None, 0)
        if not self._hook_handle:
            self.last_error = f"SetWindowsHookExW failed ({kernel32.GetLastError()})"
            self._hook_handle = None
            self._running = False
            self._started_evt.set()
            return

        self._started_evt.set()
        msg = wt.MSG()
        while self._running and user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        if self._hook_handle:
            user32.UnhookWindowsHookEx(self._hook_handle)
            self._hook_handle = None
