"""Win32 primitives ported from Freefall (`_win32.py`, `winlist.rs`, `probe.rs`, `privacy.rs`).

Provides Per-Monitor V2 DPI awareness, `(pid, creation_FILETIME)` process
identity, Store/UWP `CoreWindow` owner attribution, File Explorer shell
filtering, DWM geometry, display enumeration, and password-manager window
occlusion math.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import logging
import os
import re
import sys
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable, Sequence

logger = logging.getLogger(__name__)

# Marks every injected SendInput event in dwExtraInfo so the low-level input
# hooks ignore Notch's own input (ported from Freefall's OUR_TAG / EVENT_TAG).
OUR_TAG = 0x05C7D1FE

_DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)
_DPI_AWARE = False

_DWMWA_EXTENDED_FRAME_BOUNDS = 9
_DWMWA_CLOAKED = 14

_GWL_EXSTYLE = -20
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_APPWINDOW = 0x00040000
_WS_EX_LAYERED = 0x00080000
_WS_EX_TRANSPARENT = 0x00000020

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_PROCESS_SYNCHRONIZE = 0x00100000
_WAIT_TIMEOUT = 0x00000102

_SW_RESTORE = 9
_INPUT_KEYBOARD = 1
_KEYEVENTF_KEYUP = 0x0002
_MONITORINFOF_PRIMARY = 1

FRAME_HOST_CLASS = "ApplicationFrameWindow"
CORE_WINDOW_CLASS = "Windows.UI.Core.CoreWindow"
FRAME_HOST_IMAGE = "ApplicationFrameHost.exe"
WINDOWS_TERMINAL_IMAGE = "WindowsTerminal"

SHELL_CLASSES = frozenset({
    "Progman",
    "WorkerW",
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "#32769",
})

FOLDER_CLASSES = frozenset({"CabinetWClass", "ExploreWClass"})

PASSWORD_MANAGER_APPS: tuple[str, ...] = (
    "1password",
    "bitwarden",
    "keepassxc",
    "keepass",
    "dashlane",
    "lastpass",
    "protonpass",
    "credentialuibroker",
    "seahorse",
    "gcrprompter",
    "kwalletmanager",
)

PASSWORD_MANAGER_TITLES: tuple[tuple[str, str], ...] = (
    ("explorer", "credentialmanager"),
    ("seahorse", "passwordsandkeys"),
    ("kwalletd", "kdewallet"),
)

Rect = tuple[float, float, float, float]  # (x, y, w, h)
Bounds = tuple[int, int, int, int]  # (left, top, right, bottom)


@dataclass(frozen=True)
class TargetBinding:
    """Pins a process instance by PID plus creation FILETIME (avoids PID reuse)."""

    pid: int
    start_time: int


@dataclass(frozen=True)
class DisplayInfo:
    """Physical display geometry in virtual-screen coordinates."""

    display_id: int
    x: float
    y: float
    width: float
    height: float
    scale: float = 1.0
    is_main: bool = False

    @property
    def region(self) -> Rect:
        return (self.x, self.y, self.width, self.height)


@dataclass(frozen=True)
class RawWindow:
    """Top-level window snapshot in z-order (topmost first)."""

    hwnd: int
    pid: int
    visible: bool = False
    cloaked: bool = False
    iconic: bool = False
    tool: bool = False
    bounds: Bounds = (0, 0, 0, 0)
    window_class: str = ""
    title: str = ""
    hosted: tuple[tuple[str, int, int], ...] = field(default_factory=tuple)  # (class, pid, hwnd)
    frame_host: bool = False
    see_through: bool = False
    excluded_from_capture: bool = False

    @property
    def on_screen(self) -> bool:
        left, top, right, bottom = self.bounds
        return self.visible and not self.cloaked and not self.iconic and right > left and bottom > top

    @property
    def rect(self) -> Rect:
        left, top, right, bottom = self.bounds
        return (float(left), float(top), float(right - left), float(bottom - top))


@dataclass(frozen=True)
class WindowInfo:
    """Normalized on-screen/visible window bound to a verified TargetBinding."""

    hwnd: int
    owner: TargetBinding
    core_hwnd: int
    rect: Rect
    on_screen: bool
    title: str = ""
    process: str = ""
    image_path: str = ""
    window_class: str = ""
    active: bool = False


class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]


class _MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
    ]


class _KEYBDINPUT_MINI(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _INPUT_MINI_UNION(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT_MINI), ("_pad", ctypes.c_byte * 32)]


class _INPUT_MINI(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUT_MINI_UNION)]


def ensure_dpi_aware() -> None:
    """Enable Per-Monitor V2 DPI awareness once for the process (Freefall `_win32.py`)."""
    global _DPI_AWARE
    if _DPI_AWARE or sys.platform != "win32":
        return
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        setter = getattr(user32, "SetProcessDpiAwarenessContext", None)
        if setter is not None:
            setter.argtypes = [ctypes.c_void_p]
            setter.restype = wintypes.BOOL
            if setter(_DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2):
                _DPI_AWARE = True
                return
        # Fallback for older Windows builds: Per-Monitor v1 (2).
        shcore = ctypes.WinDLL("shcore", use_last_error=True)
        if shcore.SetProcessDpiAwareness(2) == 0:
            _DPI_AWARE = True
            return
        current = ctypes.c_int(0)
        if shcore.GetProcessDpiAwareness(None, ctypes.byref(current)) == 0 and current.value == 2:
            _DPI_AWARE = True
    except Exception as exc:
        logger.debug("DPI awareness setup skipped: %s", exc)


def filetime_to_int(low: int, high: int) -> int:
    return ((int(high) & 0xFFFFFFFF) << 32) | (int(low) & 0xFFFFFFFF)


def _squash(text: str) -> str:
    return "".join(ch.lower() for ch in text if ch.isalnum())


def _exe_stem(path: str) -> str:
    name = path.replace("\\", "/").rsplit("/", 1)[-1]
    stem, dot, ext = name.rpartition(".")
    if dot and ext.lower() == "exe":
        return stem
    return name


def is_frame_host_image(path: str) -> bool:
    name = path.replace("\\", "/").rsplit("/", 1)[-1]
    return name.lower() == FRAME_HOST_IMAGE.lower()


def is_shell_window(window_class: str) -> bool:
    return window_class in SHELL_CLASSES


def is_password_manager(exe: str, title: str = "") -> bool:
    """True if exe/title matches a known password manager or OS credential window."""
    app = _squash(_exe_stem(exe or ""))
    if app and any(app.startswith(m) for m in PASSWORD_MANAGER_APPS):
        return True
    sq_title = _squash(title or "")
    return any(app.startswith(owner) and sq_title == expected for owner, expected in PASSWORD_MANAGER_TITLES)


def rect_intersect(a: Rect, b: Rect) -> Rect | None:
    x1 = max(a[0], b[0])
    y1 = max(a[1], b[1])
    x2 = min(a[0] + a[2], b[0] + b[2])
    y2 = min(a[1] + a[3], b[1] + b[3])
    if x2 > x1 and y2 > y1:
        return (x1, y1, x2 - x1, y2 - y1)
    return None


def visible_parts(rect: Rect, above: Sequence[Rect]) -> list[Rect]:
    """Subtract every occluding rect in `above` from `rect` (Freefall `privacy.rs`)."""
    parts: list[Rect] = [rect]
    for hole in above:
        nxt: list[Rect] = []
        for p in parts:
            hit = rect_intersect(p, hole)
            if hit is None:
                nxt.append(p)
                continue
            x, y, w, h = p
            hx, hy, hw, hh = hit
            if hy > y:
                nxt.append((x, y, w, hy - y))
            if hy + hh < y + h:
                nxt.append((x, hy + hh, w, y + h - (hy + hh)))
            if hx > x:
                nxt.append((x, hy, hx - x, hh))
            if hx + hw < x + w:
                nxt.append((hx + hw, hy, x + w - (hx + hw), hh))
        parts = nxt
    return parts


def resolve_window_owner(raw: RawWindow) -> tuple[int, int]:
    """Return `(owner_pid, uia_root_hwnd)`.

    Store/UWP frames drawn by `ApplicationFrameHost.exe` are attributed to
    their inner `Windows.UI.Core.CoreWindow` process so binding one Store app
    never binds all of them (Freefall `winlist::owner`).
    """
    if raw.window_class == FRAME_HOST_CLASS and raw.frame_host:
        for child_class, child_pid, child_hwnd in raw.hosted:
            if child_class == CORE_WINDOW_CLASS and child_pid != raw.pid:
                return (child_pid, child_hwnd)
    return (raw.pid, raw.hwnd)


def ax_windows(windows: Sequence[tuple[int, str]]) -> list[int]:
    """Filter File Explorer shell windows when a folder window is present (`winlist::ax_windows`)."""
    has_folder = any(cls in FOLDER_CLASSES for _, cls in windows)
    if not has_folder:
        return [hwnd for hwnd, _ in windows]
    return [hwnd for hwnd, cls in windows if cls and not is_shell_window(cls)]


def password_manager_rects(
    raws: Sequence[RawWindow],
    exe_fn: Callable[[int], str | None],
    title_fn: Callable[[int], str] | None = None,
    target_pid: int | None = None,
) -> list[Rect]:
    """Compute visible password-manager rects (front-to-back occlusion subtracted)."""
    out: list[Rect] = []
    above: list[Rect] = []
    above_target: list[Rect] = []
    scoped = target_pid is not None
    for w in raws:
        if not w.on_screen:
            continue
        owner_pid, _ = resolve_window_owner(w)
        is_target = scoped and owner_pid == target_pid
        exe = exe_fn(owner_pid) or ""
        title = title_fn(w.hwnd) if title_fn is not None else w.title
        if is_password_manager(exe, title):
            occluders = above_target if is_target else above
            out.extend(visible_parts(w.rect, occluders))
        if not w.see_through and not w.excluded_from_capture:
            above.append(w.rect)
            if is_target:
                above_target.append(w.rect)
    return out


def refuse_private_target(name: str) -> str | None:
    """Return refusal reason for multi-app host executables (Freefall `winlist::refusal`)."""
    stem = _exe_stem(name or "").lower()
    if stem == WINDOWS_TERMINAL_IMAGE.lower():
        return (
            "Private binding cannot share Windows Terminal because its tabs can host other programs. "
            "Target the shell window directly (e.g. conhost.exe powershell)."
        )
    if stem == _exe_stem(FRAME_HOST_IMAGE).lower():
        return (
            "Private binding cannot share ApplicationFrameHost because it draws every Store app's frame. "
            "Name the Store app executable instead (e.g. Notepad or CalculatorApp)."
        )
    return None


# ---- Live Win32 queries ---------------------------------------------------

def get_process_start_time(pid: int) -> int | None:
    """Return process creation FILETIME if alive, else None (`probe::start_time`)."""
    if sys.platform != "win32" or not pid:
        return None
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION | _PROCESS_SYNCHRONIZE, False, int(pid))
    if not handle:
        return None
    try:
        # Signaled handle means exited even while another handle keeps the object alive.
        if kernel32.WaitForSingleObject(handle, 0) != _WAIT_TIMEOUT:
            return None
        created, exited, kernel, user = _FILETIME(), _FILETIME(), _FILETIME(), _FILETIME()
        if not kernel32.GetProcessTimes(
            handle, ctypes.byref(created), ctypes.byref(exited), ctypes.byref(kernel), ctypes.byref(user)
        ):
            return None
        stamp = filetime_to_int(created.dwLowDateTime, created.dwHighDateTime)
        return stamp or None
    finally:
        kernel32.CloseHandle(handle)


def get_process_image_path(pid: int) -> str | None:
    """Return full Win32 executable path for `pid`, or None."""
    if sys.platform != "win32" or not pid:
        return None
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return None
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(1024)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value
        return None
    finally:
        kernel32.CloseHandle(handle)


def get_window_pid(hwnd: int) -> int:
    if sys.platform != "win32" or not hwnd:
        return 0
    pid = wintypes.DWORD(0)
    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def get_window_class(hwnd: int) -> str:
    if sys.platform != "win32" or not hwnd:
        return ""
    buf = ctypes.create_unicode_buffer(256)
    n = ctypes.windll.user32.GetClassNameW(hwnd, buf, 256)
    return buf.value[: max(0, int(n))]


def get_real_window_class(hwnd: int) -> str:
    """Return the underlying Win32 class (`Edit` for WinForms/VCL edits)."""
    if sys.platform != "win32" or not hwnd:
        return ""
    buf = ctypes.create_unicode_buffer(256)
    n = ctypes.windll.user32.RealGetWindowClassW(hwnd, buf, 256)
    return buf.value[: min(len(buf), max(0, int(n)))]


def get_window_title(hwnd: int) -> str:
    if sys.platform != "win32" or not hwnd:
        return ""
    user32 = ctypes.windll.user32
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def get_window_bounds(hwnd: int) -> Bounds:
    if sys.platform != "win32" or not hwnd:
        return (0, 0, 0, 0)
    rect = wintypes.RECT()
    try:
        hr = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            hwnd, _DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(rect), ctypes.sizeof(rect)
        )
        if hr == 0:
            return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
    except Exception:
        pass
    if ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
    return (0, 0, 0, 0)


def is_window_cloaked(hwnd: int) -> bool:
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        cloaked = ctypes.c_int(0)
        hr = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            hwnd, _DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
        )
        return hr == 0 and bool(cloaked.value)
    except Exception:
        return False


def is_owned_by(hwnd: int, target: TargetBinding, start_time_fn: Callable[[int], int | None] | None = None) -> bool:
    """Verify `hwnd` belongs to the exact process instance (`pid` + `start_time`)."""
    if sys.platform != "win32" or not hwnd:
        return False
    if get_window_pid(hwnd) != target.pid:
        return False
    probe = start_time_fn or get_process_start_time
    return probe(target.pid) == target.start_time


def _enum_child_tuples(parent_hwnd: int) -> tuple[tuple[str, int, int], ...]:
    children: list[tuple[str, int, int]] = []
    user32 = ctypes.windll.user32
    cb_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _cb(child: int, _lp: int) -> bool:
        c = int(child)
        children.append((get_window_class(c), get_window_pid(c), c))
        return True

    user32.EnumChildWindows(parent_hwnd, cb_type(_cb), 0)
    return tuple(children)


def get_owner_of(hwnd: int, image_fn: Callable[[int], str | None] | None = None) -> tuple[int, int]:
    """Return `(owner_pid, core_or_hwnd)` for a live top-level window."""
    cls = get_window_class(hwnd)
    pid = get_window_pid(hwnd)
    if cls != FRAME_HOST_CLASS:
        return (pid, hwnd)
    lookup = image_fn or get_process_image_path
    img = lookup(pid) or ""
    if not is_frame_host_image(img):
        return (pid, hwnd)
    raw = RawWindow(
        hwnd=hwnd,
        pid=pid,
        window_class=cls,
        hosted=_enum_child_tuples(hwnd),
        frame_host=True,
    )
    return resolve_window_owner(raw)


def enum_raw_windows() -> list[RawWindow]:
    """Enumerate all top-level windows in z-order (topmost first)."""
    if sys.platform != "win32":
        return []
    ensure_dpi_aware()
    user32 = ctypes.windll.user32
    hwnds: list[int] = []
    cb_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _collect(hwnd: int, _lp: int) -> bool:
        hwnds.append(int(hwnd))
        return True

    user32.EnumWindows(cb_type(_collect), 0)

    image_cache: dict[int, str | None] = {}

    def _cached_image(pid: int) -> str | None:
        if pid not in image_cache:
            image_cache[pid] = get_process_image_path(pid)
        return image_cache[pid]

    raws: list[RawWindow] = []
    for h in hwnds:
        visible = bool(user32.IsWindowVisible(h))
        if not visible:
            continue
        cls = get_window_class(h)
        pid = get_window_pid(h)
        ex = int(user32.GetWindowLongPtrW(h, _GWL_EXSTYLE))
        is_host = cls == FRAME_HOST_CLASS and is_frame_host_image(_cached_image(pid) or "")
        hosted = _enum_child_tuples(h) if is_host else ()
        affinity = wintypes.DWORD(0)
        try:
            aff_ok = bool(user32.GetWindowDisplayAffinity(h, ctypes.byref(affinity)))
            excluded = (not aff_ok) or (affinity.value != 0)
        except Exception:
            excluded = True
        raws.append(RawWindow(
            hwnd=h,
            pid=pid,
            visible=visible,
            cloaked=is_window_cloaked(h),
            iconic=bool(user32.IsIconic(h)),
            tool=bool(ex & _WS_EX_TOOLWINDOW) and not bool(ex & _WS_EX_APPWINDOW),
            bounds=get_window_bounds(h),
            window_class=cls,
            title=get_window_title(h),
            hosted=hosted,
            frame_host=is_host,
            see_through=bool(ex & (_WS_EX_LAYERED | _WS_EX_TRANSPARENT)),
            excluded_from_capture=excluded,
        ))
    return raws


def list_window_infos() -> list[WindowInfo]:
    """Return visible non-cloaked top-level windows bound to verified process instances."""
    if sys.platform != "win32":
        return []
    user32 = ctypes.windll.user32
    fg_hwnd = int(user32.GetForegroundWindow() or 0)
    raws = enum_raw_windows()
    start_cache: dict[int, int | None] = {}
    img_cache: dict[int, str | None] = {}

    def _start(pid: int) -> int | None:
        if pid not in start_cache:
            start_cache[pid] = get_process_start_time(pid)
        return start_cache[pid]

    def _img(pid: int) -> str | None:
        if pid not in img_cache:
            img_cache[pid] = get_process_image_path(pid)
        return img_cache[pid]

    infos: list[WindowInfo] = []
    for raw in raws:
        if raw.cloaked or not raw.title.strip():
            continue
        owner_pid, core_hwnd = resolve_window_owner(raw)
        stamp = _start(owner_pid)
        if stamp is None:
            continue
        img = _img(owner_pid) or ""
        proc = os.path.basename(img).lower() if img else ""
        infos.append(WindowInfo(
            hwnd=raw.hwnd,
            owner=TargetBinding(pid=owner_pid, start_time=stamp),
            core_hwnd=core_hwnd,
            rect=raw.rect,
            on_screen=raw.on_screen,
            title=raw.title.strip(),
            process=proc,
            image_path=img,
            window_class=raw.window_class,
            active=(raw.hwnd == fg_hwnd),
        ))
    return infos


def get_password_manager_rects(target_pid: int | None = None) -> list[Rect]:
    """Live visible password-manager window rects (with front-to-back occlusion)."""
    if sys.platform != "win32":
        return []
    raws = enum_raw_windows()
    img_cache: dict[int, str | None] = {}

    def _img(pid: int) -> str | None:
        if pid not in img_cache:
            img_cache[pid] = get_process_image_path(pid)
        return img_cache[pid]

    return password_manager_rects(raws, exe_fn=_img, target_pid=target_pid)


def _display_number(device: str, fallback: int) -> int:
    match = re.search(r"(\d+)$", device or "")
    return int(match.group(1)) if match else fallback


def list_displays() -> list[DisplayInfo]:
    """Enumerate monitors in physical pixels, primary display first (`displays_win.py`)."""
    if sys.platform != "win32":
        return []
    ensure_dpi_aware()
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    found: list[DisplayInfo] = []
    cb_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

    def _collect(hmon: int, _hdc: int, _rect: object, _lp: int) -> bool:
        info = _MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(_MONITORINFOEXW)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            r = info.rcMonitor
            found.append(DisplayInfo(
                display_id=_display_number(info.szDevice, len(found) + 1),
                x=float(r.left),
                y=float(r.top),
                width=float(r.right - r.left),
                height=float(r.bottom - r.top),
                scale=1.0,
                is_main=bool(info.dwFlags & _MONITORINFOF_PRIMARY),
            ))
        return True

    user32.EnumDisplayMonitors(None, None, cb_type(_collect), 0)
    found.sort(key=lambda d: (not d.is_main, d.x, d.y))
    return found


def cursor_position() -> tuple[float, float]:
    if sys.platform != "win32":
        return (0.0, 0.0)
    ensure_dpi_aware()
    pt = wintypes.POINT()
    if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
        return (float(pt.x), float(pt.y))
    return (0.0, 0.0)


def is_start_image(path: str) -> bool:
    """True if path is Windows StartMenuExperienceHost/SearchHost/SearchApp under SystemApps."""
    parts = [p.lower() for p in path.replace("/", "\\").split("\\") if p]
    if len(parts) < 4:
        return False
    windows, system_apps, _pkg, name = parts[-4:]
    return (
        windows == "windows"
        and system_apps == "systemapps"
        and name in ("searchhost.exe", "searchapp.exe", "startmenuexperiencehost.exe")
    )


def focus_hwnd(hwnd: int) -> bool:
    """Bring `hwnd` to the foreground cleanly (restores minimized windows)."""
    if sys.platform != "win32" or not hwnd:
        return False
    user32 = ctypes.windll.user32
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, _SW_RESTORE)
    fg_hwnd = int(user32.GetForegroundWindow() or 0)
    if fg_hwnd == hwnd:
        return True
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
    if int(user32.GetForegroundWindow() or 0) != hwnd:
        # Harmless tagged Alt tap unlocks foreground restriction on Windows.
        alt_down = _INPUT_MINI(type=_INPUT_KEYBOARD, u=_INPUT_MINI_UNION(ki=_KEYBDINPUT_MINI(wVk=0x12, dwExtraInfo=OUR_TAG)))
        alt_up = _INPUT_MINI(type=_INPUT_KEYBOARD, u=_INPUT_MINI_UNION(ki=_KEYBDINPUT_MINI(wVk=0x12, dwFlags=_KEYEVENTF_KEYUP, dwExtraInfo=OUR_TAG)))
        arr = (_INPUT_MINI * 2)(alt_down, alt_up)
        user32.SendInput(2, arr, ctypes.sizeof(_INPUT_MINI))
        user32.SetForegroundWindow(hwnd)
    time.sleep(0.08)
    return int(user32.GetForegroundWindow() or 0) == hwnd


def memo_start_time() -> Callable[[int], int | None]:
    """Memoized per-read process start_time lookup."""
    cache: dict[int, int | None] = {}

    def _lookup(pid: int) -> int | None:
        if pid not in cache:
            cache[pid] = get_process_start_time(pid)
        return cache[pid]

    return _lookup
