"""Background-mode `PostMessageW` input & typing readback ported from Freefall (`background.rs`, `winlist.rs`, `win/input.rs`).

Never moves the user's cursor and never steals foreground focus. Targets only
windows verified to belong to `TargetBinding`, resolves nested editable child
windows (including Windows 11 Notepad's `RichEditD2DPT` and WinForms/VCL edits),
fails closed on password fields, and verifies typing delivery via UIA readback.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import sys
import time
from dataclasses import dataclass
from typing import Callable, Sequence

from automation.uia_driver import read_text_snapshot, uia_holds_password
from automation.win32 import (
    TargetBinding,
    get_real_window_class,
    get_window_class,
    is_owned_by,
)

WM_NULL = 0x0000
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_CHAR = 0x0102
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_MOUSEWHEEL = 0x020A
WM_MOUSEHWHEEL = 0x020E

MK_LBUTTON = 0x0001
MK_RBUTTON = 0x0002
MK_MBUTTON = 0x0010

GWL_STYLE = -16
ES_PASSWORD = 0x0020
ES_READONLY = 0x0800
SMTO_ABORTIFHUNG = 0x0002
MAPVK_VK_TO_VSC = 0

MAX_READBACK_CHARS = 65_536
READBACK_WAIT_S = 1.0
READBACK_STEP_S = 0.025
READBACK_SETTLE_S = 0.3
SETTLE_TIMEOUT_MS = 2_000

MAY_BE_PASSWORD = (
    "type_not_delivered: the field these keys would go to is or may be a password field; "
    "Background mode types into a password field only when the app reports it has keyboard focus"
)


def is_text_control_class(window_class: str) -> bool:
    lower = (window_class or "").lower()
    return lower == "edit" or lower.startswith("richedit")


def point_lparam(x: int, y: int) -> int:
    return ctypes.c_int32(((int(y) & 0xFFFF) << 16) | (int(x) & 0xFFFF)).value


def key_lparam(msg: int, scan: int, extended: bool = False) -> int:
    val = 1 | ((int(scan) & 0xFF) << 16)
    if extended:
        val |= 1 << 24
    if msg == WM_KEYUP:
        val |= (1 << 30) | (1 << 31)
    return ctypes.c_int32(val).value


def normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


@dataclass(frozen=True)
class ChildWindow:
    hwnd: int
    text_control: bool
    visible: bool
    enabled: bool
    has_area: bool
    password: bool
    read_only: bool
    under_clicked: bool = False

    @property
    def is_writable_text(self) -> bool:
        return (
            self.visible
            and self.enabled
            and self.has_area
            and (not self.password)
            and (not self.read_only)
            and self.text_control
        )


@dataclass(frozen=True)
class ThreadFocus:
    focus: tuple[int, bool] = (0, False)   # (hwnd, owned_by_target)
    caret: tuple[int, bool] = (0, False)
    active: tuple[int, bool] = (0, False)


@dataclass(frozen=True)
class KeyTarget:
    kind: str  # focus, clicked_text, unique_text, clicked, ambiguous_text, top_fallback
    hwnd: int


def background_key_target(
    thread: ThreadFocus,
    last_clicked_hwnd: int | None,
    last_click_lost: bool,
    children: Sequence[ChildWindow],
    top_hwnd: int,
) -> tuple[KeyTarget | None, str | None]:
    """Choose the background key target window (Freefall `winlist::background_key_target`)."""
    for h, owned in (thread.focus, thread.caret, thread.active):
        if h and not owned:
            return None, "off_target_window"
    for h, _ in (thread.focus, thread.caret):
        if h:
            return KeyTarget("focus", h), None

    fallback = thread.active[0] if thread.active[0] else top_hwnd
    if last_click_lost or last_clicked_hwnd == 0 or last_clicked_hwnd == top_hwnd:
        return KeyTarget("top_fallback", fallback), None

    writable = [c for c in children if c.is_writable_text]
    clicked_child: ChildWindow | None = None
    if last_clicked_hwnd is not None:
        exact = next((c for c in children if c.hwnd == last_clicked_hwnd), None)
        if exact is None:
            return None, MAY_BE_PASSWORD
        if exact.password or any(c.under_clicked and c.password for c in children):
            return None, MAY_BE_PASSWORD
        if exact.is_writable_text:
            return KeyTarget("clicked_text", last_clicked_hwnd), None
        under = [c.hwnd for c in writable if c.under_clicked]
        if len(under) == 1:
            return KeyTarget("clicked_text", under[0]), None
        clicked_child = exact

    if len(writable) == 1:
        return KeyTarget("unique_text", writable[0].hwnd), None
    if len(writable) > 1:
        return KeyTarget("ambiguous_text", fallback), None
    if clicked_child is not None and clicked_child.visible and clicked_child.enabled:
        return KeyTarget("clicked", clicked_child.hwnd), None
    return KeyTarget("top_fallback", fallback), None


@dataclass(frozen=True)
class FieldSnapshot:
    text: str
    selection: str | None = None


def verify_typed(
    before: FieldSnapshot,
    expected: str,
    read_after: Callable[[], str | None],
    settle_fn: Callable[[], bool],
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[bool, str | None]:
    """Poll text after background typing; never leaks typed or field text (`background::verify_typed`)."""
    if not expected:
        return True, None
    norm_exp = normalize_newlines(expected)
    if before.selection is not None:
        if normalize_newlines(before.selection) == norm_exp:
            return True, None
    elif norm_exp in normalize_newlines(before.text):
        return True, None

    before_norm = normalize_newlines(before.text)

    def _changed_within(limit_s: float) -> bool | None:
        waited = 0.0
        while True:
            after = read_after()
            if after is None:
                return None
            if normalize_newlines(after) != before_norm:
                return True
            if waited >= limit_s:
                return False
            step = min(READBACK_STEP_S, limit_s - waited)
            sleep_fn(step)
            waited += step

    first = _changed_within(READBACK_WAIT_S)
    if first is None or first is True:
        return True, None
    if not settle_fn():
        return True, None
    second = _changed_within(READBACK_SETTLE_S)
    if second is None or second is True:
        return True, None
    return False, (
        "type_not_delivered: the target control's text did not change; "
        "check a fresh screenshot before typing it again"
    )


class _GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND),
        ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND),
        ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND),
        ("hwndCaret", wintypes.HWND),
        ("rcCaret", wintypes.RECT),
    ]


class BackgroundInput:
    """Non-intrusive `PostMessageW` input driver scoped to a `TargetBinding`."""

    def __init__(self) -> None:
        self._last_clicked: tuple[TargetBinding, int] | None = None

    def _is_text_control(self, hwnd: int) -> bool:
        return is_text_control_class(get_window_class(hwnd)) or is_text_control_class(get_real_window_class(hwnd))

    def _edit_style(self, hwnd: int) -> int:
        return int(ctypes.windll.user32.GetWindowLongPtrW(hwnd, GWL_STYLE)) & 0xFFFFFFFF

    def _is_password_style(self, hwnd: int) -> bool:
        return self._is_text_control(hwnd) and bool(self._edit_style(hwnd) & ES_PASSWORD)

    def _thread_focus(self, top_hwnd: int, target: TargetBinding) -> ThreadFocus:
        user32 = ctypes.windll.user32
        tid = user32.GetWindowThreadProcessId(top_hwnd, None)
        gui = _GUITHREADINFO()
        gui.cbSize = ctypes.sizeof(_GUITHREADINFO)
        if not user32.GetGUIThreadInfo(tid, ctypes.byref(gui)):
            return ThreadFocus()

        def _tag(hwnd: int | None) -> tuple[int, bool]:
            h = int(hwnd or 0)
            return (h, bool(h) and is_owned_by(h, target))

        return ThreadFocus(
            focus=_tag(gui.hwndFocus),
            caret=_tag(gui.hwndCaret),
            active=_tag(gui.hwndActive),
        )

    def _child_windows(
        self,
        top_hwnd: int,
        target: TargetBinding,
        clicked_hwnd: int | None,
    ) -> list[ChildWindow]:
        user32 = ctypes.windll.user32
        hwnds: list[int] = []
        cb_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _collect(h: int, _lp: int) -> bool:
            hwnds.append(int(h))
            return True

        user32.EnumChildWindows(top_hwnd, cb_type(_collect), 0)
        is_hung = bool(user32.IsHungAppWindow(top_hwnd))
        out: list[ChildWindow] = []
        for h in hwnds:
            if not is_owned_by(h, target):
                continue
            text_ctrl = self._is_text_control(h)
            style = self._edit_style(h)
            r = wintypes.RECT()
            has_rect = bool(user32.GetWindowRect(h, ctypes.byref(r)))
            has_area = has_rect and r.right > r.left and r.bottom > r.top
            under = bool(clicked_hwnd and (h == clicked_hwnd or user32.IsChild(clicked_hwnd, h)))
            if text_ctrl or under:
                pw = (text_ctrl and bool(style & ES_PASSWORD)) or is_hung or uia_holds_password(h)
            else:
                pw = True
            out.append(ChildWindow(
                hwnd=h,
                text_control=text_ctrl,
                visible=bool(user32.IsWindowVisible(h)),
                enabled=bool(user32.IsWindowEnabled(h)),
                has_area=has_area,
                password=pw,
                read_only=(text_ctrl and bool(style & ES_READONLY)),
                under_clicked=under,
            ))
        return out

    def _resolve_key_hwnd(self, top_hwnd: int, target: TargetBinding, reject_ambiguous: bool) -> tuple[int | None, str | None]:
        user32 = ctypes.windll.user32
        thread = self._thread_focus(top_hwnd, target)
        last_clicked_hwnd: int | None = None
        last_click_lost = False
        if self._last_clicked is not None and self._last_clicked[0] == target:
            raw = self._last_clicked[1]
            if user32.IsWindow(raw) and is_owned_by(raw, target) and (raw == top_hwnd or user32.IsChild(top_hwnd, raw)):
                last_clicked_hwnd = raw
            else:
                last_click_lost = True
        children = []
        if thread.focus[0] == 0 and thread.caret[0] == 0:
            children = self._child_windows(top_hwnd, target, last_clicked_hwnd)
        chosen, err = background_key_target(thread, last_clicked_hwnd, last_click_lost, children, top_hwnd)
        if err or chosen is None:
            return None, err or "off_target_window"
        if reject_ambiguous and chosen.kind == "ambiguous_text":
            return None, "type_not_delivered: target window has multiple text fields; click one first."
        if not is_owned_by(chosen.hwnd, target):
            return None, "off_target_window"
        if chosen.kind in ("clicked_text", "unique_text", "clicked"):
            if self._is_password_style(chosen.hwnd) or uia_holds_password(chosen.hwnd):
                return None, MAY_BE_PASSWORD
        return chosen.hwnd, None

    def click_at(
        self,
        x: int,
        y: int,
        target: TargetBinding,
        button: str = "left",
        double: bool = False,
    ) -> dict[str, object]:
        if sys.platform != "win32":
            return {"success": False, "error": "Windows background input requires win32."}
        user32 = ctypes.windll.user32
        pt = wintypes.POINT(int(x), int(y))
        hwnd = int(user32.WindowFromPoint(pt) or 0)
        if not is_owned_by(hwnd, target):
            return {"success": False, "error": "off_target_window: point is not on the target app."}
        client_pt = wintypes.POINT(int(x), int(y))
        user32.ScreenToClient(hwnd, ctypes.byref(client_pt))
        lp = point_lparam(client_pt.x, client_pt.y)
        btn = (button or "left").strip().lower()
        if btn == "right":
            down, up, mk = WM_RBUTTONDOWN, WM_RBUTTONUP, MK_RBUTTON
        elif btn == "middle":
            down, up, mk = WM_MBUTTONDOWN, WM_MBUTTONUP, MK_MBUTTON
        else:
            down, up, mk = WM_LBUTTONDOWN, WM_LBUTTONUP, MK_LBUTTON

        clicks = 2 if double else 1
        for _ in range(clicks):
            if not user32.PostMessageW(hwnd, down, mk, lp):
                return {"success": False, "error": "PostMessageW mouse down failed."}
            if not user32.PostMessageW(hwnd, up, 0, lp):
                return {"success": False, "error": "PostMessageW mouse up failed."}
        self._last_clicked = (target, hwnd)
        return {"success": True, "via": "pid-events", "x": int(x), "y": int(y), "button": btn, "double": bool(double)}

    def scroll_at(self, x: int, y: int, target: TargetBinding, dx: int = 0, dy: int = 0) -> dict[str, object]:
        if sys.platform != "win32":
            return {"success": False, "error": "Windows background input requires win32."}
        user32 = ctypes.windll.user32
        pt = wintypes.POINT(int(x), int(y))
        hwnd = int(user32.WindowFromPoint(pt) or 0)
        if not is_owned_by(hwnd, target):
            return {"success": False, "error": "off_target_window: point is not on the target app."}
        # Wheel messages keep screen coordinates on Win32.
        lp = point_lparam(int(x), int(y))
        up_units = max(-32768, min(32767, int(dy) * 40))
        right_units = max(-32768, min(32767, -int(dx) * 40))
        if up_units:
            user32.PostMessageW(hwnd, WM_MOUSEWHEEL, (up_units & 0xFFFF) << 16, lp)
        if right_units:
            user32.PostMessageW(hwnd, WM_MOUSEHWHEEL, (right_units & 0xFFFF) << 16, lp)
        return {"success": True, "via": "pid-events", "x": int(x), "y": int(y), "dx": int(dx), "dy": int(dy)}

    def type_text(
        self,
        text: str,
        top_hwnd: int,
        target: TargetBinding,
        press_enter: bool = False,
    ) -> dict[str, object]:
        if sys.platform != "win32":
            return {"success": False, "error": "Windows background input requires win32."}
        user32 = ctypes.windll.user32
        content = str(text or "")
        hwnd, err = self._resolve_key_hwnd(top_hwnd, target, reject_ambiguous=True)
        if err or not hwnd:
            return {"success": False, "error": err or "off_target_window"}

        can_readback = (
            bool(content)
            and (not press_enter)
            and len(content) <= MAX_READBACK_CHARS
            and all(ord(ch) >= 32 and ord(ch) != 127 for ch in content)
            and not self._is_password_style(hwnd)
        )
        before_snap: FieldSnapshot | None = None
        if can_readback:
            snap = read_text_snapshot(hwnd, target, max_chars=MAX_READBACK_CHARS)
            if snap is not None:
                before_snap = FieldSnapshot(text=snap[0], selection=snap[1])

        normalized = content.replace("\r\n", "\n")
        for ch in normalized:
            if ch in ("\n", "\r"):
                scan = int(user32.MapVirtualKeyW(0x0D, MAPVK_VK_TO_VSC))
                user32.PostMessageW(hwnd, WM_KEYDOWN, 0x0D, key_lparam(WM_KEYDOWN, scan))
                user32.PostMessageW(hwnd, WM_KEYUP, 0x0D, key_lparam(WM_KEYUP, scan))
            elif ch == "\t":
                scan = int(user32.MapVirtualKeyW(0x09, MAPVK_VK_TO_VSC))
                user32.PostMessageW(hwnd, WM_KEYDOWN, 0x09, key_lparam(WM_KEYDOWN, scan))
                user32.PostMessageW(hwnd, WM_KEYUP, 0x09, key_lparam(WM_KEYUP, scan))
            else:
                encoded = ch.encode("utf-16-le")
                for i in range(0, len(encoded), 2):
                    unit = encoded[i] | (encoded[i + 1] << 8)
                    user32.PostMessageW(hwnd, WM_CHAR, unit, 1)

        if press_enter:
            scan = int(user32.MapVirtualKeyW(0x0D, MAPVK_VK_TO_VSC))
            user32.PostMessageW(hwnd, WM_KEYDOWN, 0x0D, key_lparam(WM_KEYDOWN, scan))
            user32.PostMessageW(hwnd, WM_KEYUP, 0x0D, key_lparam(WM_KEYUP, scan))

        if before_snap is not None:
            def _read_after() -> str | None:
                if not user32.IsWindow(hwnd) or not is_owned_by(hwnd, target) or self._is_password_style(hwnd):
                    return None
                s = read_text_snapshot(hwnd, target, max_chars=MAX_READBACK_CHARS)
                return s[0] if s is not None else None

            def _settle() -> bool:
                res = wintypes.DWORD(0)
                return bool(user32.SendMessageTimeoutW(hwnd, WM_NULL, 0, 0, SMTO_ABORTIFHUNG, SETTLE_TIMEOUT_MS, ctypes.byref(res)))

            ok, v_err = verify_typed(before_snap, content, _read_after, _settle)
            if not ok:
                return {"success": False, "error": v_err}

        return {"success": True, "via": "pid-events", "chars": len(content), "pressed_enter": bool(press_enter)}

    def press_plain_key(self, vk: int, extended: bool, top_hwnd: int, target: TargetBinding) -> dict[str, object]:
        if sys.platform != "win32":
            return {"success": False, "error": "Windows background input requires win32."}
        hwnd, err = self._resolve_key_hwnd(top_hwnd, target, reject_ambiguous=False)
        if err or not hwnd:
            return {"success": False, "error": err or "off_target_window"}
        user32 = ctypes.windll.user32
        scan = int(user32.MapVirtualKeyW(vk, MAPVK_VK_TO_VSC))
        user32.PostMessageW(hwnd, WM_KEYDOWN, vk, key_lparam(WM_KEYDOWN, scan, extended))
        user32.PostMessageW(hwnd, WM_KEYUP, vk, key_lparam(WM_KEYUP, scan, extended))
        time.sleep(0.03)
        return {"success": True, "via": "pid-events", "vk": int(vk)}
