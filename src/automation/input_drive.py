"""Drive-mode `SendInput` driver ported from Freefall (`keys.rs`, `act/windows.py`, `win/input.rs`).

Features:
- Every event tagged with `OUR_TAG` in `dwExtraInfo`.
- Paced Unicode typing: 1 character per `SendInput` call with 15 ms gap (avoids Win11 Notepad drops).
- `VkKeyScanExW` keyboard layout resolution for punctuation keys.
- Side-specific modifier guard (refuses to start while user holds Shift/Ctrl/Alt/Win).
- Held key/button tracking with guaranteed release on partial `SendInput` or abort.
- Per-character `TypingWatch` checking user input count, modifiers, and foreground window.
- Pixel-center virtual-screen mapping, `scroll`, and `drag`.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import sys
import time
from dataclasses import dataclass, field
from typing import Callable, Sequence

from automation.win32 import (
    OUR_TAG,
    ensure_dpi_aware,
    get_process_image_path,
    get_window_pid,
    is_start_image,
)

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79
MONITOR_DEFAULTTONULL = 0

WHEEL_DELTA = 120
LINES_PER_NOTCH = 3
TYPE_GAP_S = 0.015
MAX_DRIVE_TYPE_CHARS = 1_000
START_KEY_FRESH_S = 5.0

MODIFIER_VKS: tuple[int, ...] = (0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C)

VK_NAMES: dict[str, int] = {
    **{chr(c): ord(chr(c).upper()) for c in range(ord("a"), ord("z") + 1)},
    **{chr(c): c for c in range(ord("0"), ord("9") + 1)},
    **{f"f{i}": 0x70 + i - 1 for i in range(1, 13)},
    "enter": 0x0D, "return": 0x0D,
    "tab": 0x09,
    "space": 0x20,
    "backspace": 0x08, "back": 0x08,
    "delete": 0x2E, "del": 0x2E, "forwarddelete": 0x2E,
    "insert": 0x2D, "ins": 0x2D,
    "esc": 0x1B, "escape": 0x1B,
    "capslock": 0x14, "printscreen": 0x2C,
    "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pgup": 0x21,
    "pagedown": 0x22, "pgdn": 0x22,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "shift": 0xA0, "rightshift": 0xA1,
    "ctrl": 0xA2, "control": 0xA2, "rightctrl": 0xA3, "rightcontrol": 0xA3,
    "alt": 0xA4, "option": 0xA4, "menu": 0xA4, "rightalt": 0xA5, "rightoption": 0xA5,
    "win": 0x5B, "cmd": 0x5B, "super": 0x5B, "lwin": 0x5B, "rightwin": 0x5C, "rightcmd": 0x5C,
    "mute": 0xAD, "volumedown": 0xAE, "volumeup": 0xAF,
}

EXTENDED_VKS = frozenset({
    0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28,
    0x2D, 0x2E, 0x5B, 0x5C, 0xA3, 0xA5, 0xAD, 0xAE, 0xAF,
})

_START_CHORDS = frozenset({
    frozenset({0x5B}),
    frozenset({0x5B, 0x53}),
    frozenset({0xA2, 0x1B}),
})

BUTTON_FLAGS = {
    "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
    "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
    "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
}


def wheel_units(lines: int) -> int | None:
    """Convert scroll lines to Win32 wheel units (40 per line), or None if out of i16 range."""
    units = int(lines) * (WHEEL_DELTA // LINES_PER_NOTCH)
    if -32768 <= units <= 32767:
        return units
    return None


def absolute_coord(point: float, origin: int, size: int) -> int | None:
    """Map global physical pixel center to SendInput 0..65535 space (`keys::absolute`)."""
    pixel = int(point // 1) - int(origin)
    if not (0 < size <= 65536 and 0 <= pixel < size):
        return None
    return int((((pixel + 0.5) * 65536.0 / size) - 0.5) + 0.9999999)


def layout_vk(ch: str, scan: int) -> tuple[int | None, str | None]:
    """Decode `VkKeyScanExW` result; refuses keys needing extra modifiers (`keys::layout_vk`)."""
    if scan == -1:
        return None, f"Key {ch!r} is not on the target keyboard layout."
    vk = scan & 0xFF
    shift = (scan >> 8) & 0xFF
    if shift & 0x07:
        return None, f"Key {ch!r} requires a modifier on this keyboard layout; use type_text instead."
    return vk, None


def modifier_guard(
    is_down_fn: Callable[[int], bool],
    agent_holds: Sequence[int] = (),
) -> str | None:
    """Refuse Drive input if the user physically holds Shift/Ctrl/Alt/Win (`keys::modifier_guard`)."""
    held_set = set(agent_holds)
    for vk in MODIFIER_VKS:
        if vk not in held_set and is_down_fn(vk):
            return "Release Shift, Ctrl, Alt, and Win before Notch sends input."
    return None


class TypingWatch:
    """Per-character abort check during Drive-mode typing (`keys::TypingWatch`)."""

    def __init__(
        self,
        user_input_fn: Callable[[], int],
        modifiers_fn: Callable[[Sequence[int]], str | None],
        front_fn: Callable[[], int],
        is_start_fn: Callable[[int], bool] | None = None,
    ) -> None:
        self._user_input_fn = user_input_fn
        self._modifiers_fn = modifiers_fn
        self._front_fn = front_fn
        self._is_start_fn = is_start_fn
        self._start_count = user_input_fn()
        self._window: int | None = None

    def check(self, agent_holds: Sequence[int] = ()) -> str | None:
        count = self._user_input_fn()
        if count < 0:
            return "interrupted: input hooks were lost."
        if count != self._start_count:
            return "interrupted: user input detected while typing."
        mod_err = self._modifiers_fn(agent_holds)
        if mod_err:
            return mod_err
        now = self._front_fn()
        if self._window is None:
            self._window = now
        elif now != self._window:
            if self._is_start_fn is not None and self._is_start_fn(now):
                self._window = now
                return None
            return "off_target_window: another window came to the front while typing."
        return None


def resolve_key_combo(combo: str, layout_fn: Callable[[str], int | None] | None = None) -> tuple[list[tuple[int, bool]], str | None]:
    """Parse `'ctrl+shift+t'` into `[(vk, is_extended), ...]`."""
    parts = [p.strip().lower() for p in (combo or "").split("+") if p.strip()]
    if not parts:
        return [], f"Invalid key combination '{combo}'."
    resolved: list[tuple[int, bool]] = []
    for part in parts:
        vk = VK_NAMES.get(part)
        if vk is None:
            if len(part) == 1 and layout_fn is not None:
                scan = layout_fn(part)
                if scan is not None:
                    vk, err = layout_vk(part, scan)
                    if err:
                        return [], err
            if vk is None:
                return [], f"Unsupported key '{part}' in '{combo}'."
        resolved.append((vk, vk in EXTENDED_VKS))
    return resolved, None


def is_modifier_combo(keys: Sequence[tuple[int, bool]]) -> bool:
    mod_set = set(MODIFIER_VKS)
    return any(vk in mod_set for vk, _ in keys)


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUT_UNION)]


def _mouse(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> _INPUT:
    return _INPUT(type=INPUT_MOUSE, mi=_MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, OUR_TAG))


def _key(vk: int = 0, scan: int = 0, flags: int = 0) -> _INPUT:
    return _INPUT(type=INPUT_KEYBOARD, ki=_KEYBDINPUT(vk, scan, flags, 0, OUR_TAG))


@dataclass
class HeldState:
    keys: list[tuple[int, bool]] = field(default_factory=list)
    buttons: list[str] = field(default_factory=list)

    @property
    def vks(self) -> list[int]:
        return [vk for vk, _ in self.keys]

    def clear(self) -> None:
        self.keys.clear()
        self.buttons.clear()


class DriveInput:
    """Tagged, paced, guarded `SendInput` driver."""

    def __init__(self, user_input_count_fn: Callable[[], int] | None = None) -> None:
        self._user_input_count_fn = user_input_count_fn or (lambda: 0)
        self._held = HeldState()
        self._start_key_at: float | None = None

    def _send(self, inputs: list[_INPUT]) -> int:
        if sys.platform != "win32" or not inputs:
            return 0
        arr = (_INPUT * len(inputs))(*inputs)
        return int(ctypes.windll.user32.SendInput(len(inputs), arr, ctypes.sizeof(_INPUT)))

    def _virtual_screen(self) -> tuple[int, int, int, int]:
        u = ctypes.windll.user32
        return (
            int(u.GetSystemMetrics(SM_XVIRTUALSCREEN)),
            int(u.GetSystemMetrics(SM_YVIRTUALSCREEN)),
            max(1, int(u.GetSystemMetrics(SM_CXVIRTUALSCREEN))),
            max(1, int(u.GetSystemMetrics(SM_CYVIRTUALSCREEN))),
        )

    def _layout_lookup(self, ch: str) -> int | None:
        u = ctypes.windll.user32
        fg = u.GetForegroundWindow()
        tid = u.GetWindowThreadProcessId(fg, None) if fg else 0
        hkl = u.GetKeyboardLayout(tid)
        units = ch.encode("utf-16-le")
        if len(units) != 2:
            return None
        code = units[0] | (units[1] << 8)
        return int(u.VkKeyScanExW(code, hkl))

    def _is_vk_down(self, vk: int) -> bool:
        return bool(ctypes.windll.user32.GetAsyncKeyState(int(vk)) & 0x8000)

    def _check_modifiers(self) -> str | None:
        return modifier_guard(self._is_vk_down, self._held.vks)

    def release_all(self) -> None:
        if sys.platform != "win32":
            self._held.clear()
            return
        events: list[_INPUT] = []
        for btn in reversed(self._held.buttons):
            _, up_flag = BUTTON_FLAGS.get(btn, BUTTON_FLAGS["left"])
            events.append(_mouse(up_flag))
        for vk, ext in reversed(self._held.keys):
            flags = KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if ext else 0)
            events.append(_key(vk=vk, flags=flags))
        if events:
            self._send(events)
        self._held.clear()

    def _move_event(self, x: int, y: int) -> tuple[_INPUT | None, str | None]:
        u = ctypes.windll.user32
        pt = wintypes.POINT(int(x), int(y))
        if not u.MonitorFromPoint(pt, MONITOR_DEFAULTTONULL):
            return None, f"Coordinates ({x}, {y}) are outside visible monitors."
        vx, vy, vw, vh = self._virtual_screen()
        ax = absolute_coord(x, vx, vw)
        ay = absolute_coord(y, vy, vh)
        if ax is None or ay is None:
            return None, f"Coordinates ({x}, {y}) are outside the addressable virtual screen."
        return _mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, dx=ax, dy=ay), None

    def click(self, x: int, y: int, button: str = "left", double: bool = False) -> dict[str, object]:
        if sys.platform != "win32":
            return {"success": False, "error": "Windows SendInput requires win32."}
        ensure_dpi_aware()
        move_ev, err = self._move_event(x, y)
        if err or move_ev is None:
            return {"success": False, "error": err or "Invalid coordinates."}
        btn = (button or "left").strip().lower()
        down_flag, up_flag = BUTTON_FLAGS.get(btn, BUTTON_FLAGS["left"])
        events = [move_ev]
        clicks = 2 if double else 1
        for _ in range(clicks):
            events.append(_mouse(down_flag))
            events.append(_mouse(up_flag))
        sent = self._send(events)
        if sent < len(events):
            self.release_all()
            return {"success": False, "error": "SendInput blocked part way (UIPI or secure desktop)."}
        return {"success": True, "via": "hid-events", "x": int(x), "y": int(y), "button": btn, "double": bool(double)}

    def drag(self, x1: int, y1: int, x2: int, y2: int, button: str = "left", steps: int = 8) -> dict[str, object]:
        if sys.platform != "win32":
            return {"success": False, "error": "Windows SendInput requires win32."}
        ensure_dpi_aware()
        start_ev, err = self._move_event(x1, y1)
        if err or start_ev is None:
            return {"success": False, "error": err or "Invalid start coordinates."}
        end_ev, err = self._move_event(x2, y2)
        if err or end_ev is None:
            return {"success": False, "error": err or "Invalid end coordinates."}
        btn = (button or "left").strip().lower()
        down_flag, up_flag = BUTTON_FLAGS.get(btn, BUTTON_FLAGS["left"])
        if self._send([start_ev, _mouse(down_flag)]) < 2:
            self.release_all()
            return {"success": False, "error": "SendInput blocked during drag start."}
        self._held.buttons.append(btn)
        try:
            count = max(1, min(32, int(steps)))
            for i in range(1, count + 1):
                ix = round(x1 + (x2 - x1) * (i / count))
                iy = round(y1 + (y2 - y1) * (i / count))
                step_ev, _ = self._move_event(ix, iy)
                if step_ev is not None:
                    self._send([step_ev])
                time.sleep(0.01)
            self._send([_mouse(up_flag)])
            self._held.buttons.remove(btn)
        except Exception:
            self.release_all()
            raise
        return {"success": True, "via": "hid-events", "from": [x1, y1], "to": [x2, y2], "button": btn}

    def scroll(self, x: int, y: int, dx: int = 0, dy: int = 0) -> dict[str, object]:
        if sys.platform != "win32":
            return {"success": False, "error": "Windows SendInput requires win32."}
        ensure_dpi_aware()
        move_ev, err = self._move_event(x, y)
        if err or move_ev is None:
            return {"success": False, "error": err or "Invalid coordinates."}
        up_units = wheel_units(dy)
        left_units = wheel_units(dx)
        if up_units is None or left_units is None:
            return {"success": False, "error": "Scroll distance exceeds Windows wheel range."}
        events = [move_ev]
        if up_units:
            events.append(_mouse(MOUSEEVENTF_WHEEL, data=up_units))
        if left_units:
            events.append(_mouse(MOUSEEVENTF_HWHEEL, data=-left_units))
        sent = self._send(events)
        if sent < len(events):
            return {"success": False, "error": "SendInput scroll blocked."}
        return {"success": True, "via": "hid-events", "x": int(x), "y": int(y), "dx": int(dx), "dy": int(dy)}

    def press_keys(self, combo: str) -> dict[str, object]:
        keys, err = resolve_key_combo(combo, layout_fn=self._layout_lookup if sys.platform == "win32" else None)
        if err:
            return {"success": False, "error": err}
        if sys.platform != "win32":
            return {"success": False, "error": "Windows SendInput requires win32."}
        ensure_dpi_aware()
        mod_err = self._check_modifiers()
        if mod_err:
            return {"success": False, "error": mod_err}
        downs = []
        for vk, ext in keys:
            flags = KEYEVENTF_EXTENDEDKEY if ext else 0
            downs.append(_key(vk=vk, flags=flags))
        ups = []
        for vk, ext in reversed(keys):
            flags = KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if ext else 0)
            ups.append(_key(vk=vk, flags=flags))

        sent_downs = self._send(downs)
        if sent_downs < len(downs):
            # Release only the keys that went down.
            for vk, ext in reversed(keys[:sent_downs]):
                self._send([_key(vk=vk, flags=KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if ext else 0))])
            return {"success": False, "error": "SendInput blocked part way (UIPI or secure desktop)."}
        self._held.keys.extend(keys)
        self._send(ups)
        self._held.keys.clear()
        if frozenset(vk for vk, _ in keys) in _START_CHORDS:
            self._start_key_at = time.monotonic()
        else:
            self._start_key_at = None
        time.sleep(0.05)
        return {"success": True, "via": "hid-events", "keys": combo}

    def type_text(self, text: str, press_enter: bool = False) -> dict[str, object]:
        if sys.platform != "win32":
            return {"success": False, "error": "Windows SendInput requires win32."}
        ensure_dpi_aware()
        content = str(text or "").replace("\r\n", "\n")
        if len(content) > MAX_DRIVE_TYPE_CHARS:
            return {
                "success": False,
                "error": f"Text too long for Drive typing ({len(content)} > {MAX_DRIVE_TYPE_CHARS} chars); split it into chunks.",
            }
        mod_err = self._check_modifiers()
        if mod_err:
            return {"success": False, "error": mod_err}

        after_start = self._start_key_at is not None and (time.monotonic() - self._start_key_at) <= START_KEY_FRESH_S
        self._start_key_at = None

        def _is_start(hwnd: int) -> bool:
            img = get_process_image_path(get_window_pid(hwnd)) or ""
            return is_start_image(img)

        watch = TypingWatch(
            user_input_fn=self._user_input_count_fn,
            modifiers_fn=lambda held: modifier_guard(self._is_vk_down, held),
            front_fn=lambda: int(ctypes.windll.user32.GetForegroundWindow() or 0),
            is_start_fn=_is_start if after_start else None,
        )

        # Freefall #939: 1 character per SendInput call, 15 ms apart.
        for idx, ch in enumerate(content):
            if idx > 0:
                time.sleep(TYPE_GAP_S)
                stop_err = watch.check(self._held.vks)
                if stop_err:
                    self.release_all()
                    return {"success": False, "error": stop_err, "typed_chars": idx}
            events: list[_INPUT] = []
            if ch in ("\n", "\r"):
                events.extend([_key(vk=0x0D), _key(vk=0x0D, flags=KEYEVENTF_KEYUP)])
            elif ch == "\t":
                events.extend([_key(vk=0x09), _key(vk=0x09, flags=KEYEVENTF_KEYUP)])
            else:
                units = ch.encode("utf-16-le")
                for pos in range(0, len(units), 2):
                    code_unit = units[pos] | (units[pos + 1] << 8)
                    events.append(_key(scan=code_unit, flags=KEYEVENTF_UNICODE))
                    events.append(_key(scan=code_unit, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
            sent = self._send(events)
            if sent < len(events):
                self.release_all()
                return {
                    "success": False,
                    "error": "SendInput blocked part way (UIPI or secure desktop).",
                    "typed_chars": idx,
                }

        if press_enter:
            self._send([_key(vk=0x0D), _key(vk=0x0D, flags=KEYEVENTF_KEYUP)])
        return {"success": True, "via": "hid-events", "chars": len(content), "pressed_enter": bool(press_enter)}
