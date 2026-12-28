"""Unified Freefall-inspired Windows desktop automation engine for Notch."""

from __future__ import annotations

import logging
import os
import shlex
import subprocess
import sys
import time
import unicodedata
import webbrowser
from typing import Any, Optional
from urllib.parse import urlparse

from automation.app_locator import AppLocator, is_active_window_target
from automation.capture import ScreenCapture
from automation.clipboard import clipboard as _clipboard_op
from automation.clipboard import get_clipboard, set_clipboard
from automation.elements import MAX_ELEMENTS
from automation.input_bg import BackgroundInput
from automation.input_drive import DriveInput, is_modifier_combo, resolve_key_combo
from automation.safety import InputMonitor
from automation.uia_driver import WinUiaDriver
from automation.win32 import (
    TargetBinding,
    WindowInfo,
    ax_windows,
    ensure_dpi_aware,
    focus_hwnd,
    get_owner_of,
    get_window_title,
    list_window_infos,
    refuse_private_target,
)

logger = logging.getLogger(__name__)


def _normalize_label(text: str | None) -> str:
    if not text:
        return ""
    norm = unicodedata.normalize("NFKC", str(text))
    return " ".join(norm.strip().lower().split())


class DesktopEngine:
    """Single cohesive automation facade combining Freefall-ported Windows drivers."""

    def __init__(
        self,
        locator: AppLocator | None = None,
        monitor: InputMonitor | None = None,
        hide_password_managers: bool = True,
    ) -> None:
        self.locator = locator if locator is not None else AppLocator()
        self.monitor = monitor
        self.uia = WinUiaDriver()
        self.bg_input = BackgroundInput()
        self.drive_input = DriveInput(
            user_input_count_fn=monitor.user_input_count if monitor is not None else None
        )
        self.capture = ScreenCapture(
            find_hwnd_fn=self._find_window_hwnd,
            hide_password_managers=hide_password_managers,
        )

    def attach_monitor(self, monitor: InputMonitor | None) -> None:
        self.monitor = monitor
        self.drive_input._user_input_count_fn = (
            monitor.user_input_count if monitor is not None else (lambda: 0)
        )

    def release_all(self) -> None:
        self.drive_input.release_all()

    # ---- Window Discovery & Process Identity -------------------------------
    def list_windows(self) -> dict[str, Any]:
        if sys.platform != "win32":
            return {"success": False, "error": "Windows desktop automation requires win32."}
        infos = list_window_infos()
        windows = [
            {
                "hwnd": info.hwnd,
                "title": info.title,
                "process": info.process,
                "pid": info.owner.pid,
                "start_time": info.owner.start_time,
                "active": info.active,
            }
            for info in infos
        ]
        return {"success": True, "windows": windows}

    def _resolve_window_info(self, target: str | int | None) -> WindowInfo | None:
        if sys.platform != "win32":
            return None
        infos = list_window_infos()
        if not infos:
            return None

        if target is None or is_active_window_target(str(target)):
            return next((w for w in infos if w.active), infos[0])

        if isinstance(target, int) or (isinstance(target, str) and target.strip().isdigit()):
            hwnd = int(str(target).strip())
            return next((w for w in infos if w.hwnd == hwnd), None)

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

        if expected_procs:
            for win in infos:
                if win.process in expected_procs:
                    return win
        for win in infos:
            if title_hint in win.title.lower() or query_lower in win.process:
                return win
        return None

    def _find_window_hwnd(self, target: str | int | None) -> int | None:
        info = self._resolve_window_info(target)
        return info.hwnd if info is not None else None

    def _target_root_hwnds(self, binding: TargetBinding) -> list[int]:
        infos = [w for w in list_window_infos() if w.owner == binding]
        filtered = ax_windows([(w.hwnd, w.window_class) for w in infos])
        roots: list[int] = []
        for hwnd in filtered:
            owner_pid, root = get_owner_of(hwnd)
            if owner_pid == binding.pid and root not in roots:
                roots.append(root)
        return roots

    def focus_window(self, target: str | int) -> dict[str, Any]:
        if sys.platform != "win32":
            return {"success": False, "error": "Windows desktop automation requires win32."}
        info = self._resolve_window_info(target)
        if info is None:
            return {"success": False, "error": f"No visible window found matching '{target}'."}
        if not focus_hwnd(info.hwnd):
            return {"success": False, "error": f"Could not focus window '{info.title or target}'."}
        return {
            "success": True,
            "hwnd": info.hwnd,
            "pid": info.owner.pid,
            "start_time": info.owner.start_time,
            "title": info.title,
            "process": info.process,
        }

    # ---- App & Browser Launch ----------------------------------------------
    def open_app(self, app_name: str, focus_existing: bool = True) -> dict[str, Any]:
        name = (app_name or "").strip()
        if not name:
            return {"success": False, "error": "app_name is required."}

        if focus_existing:
            existing = self._resolve_window_info(name)
            if existing is not None:
                res = self.focus_window(existing.hwnd)
                if res.get("success"):
                    return {"success": True, "action": "focused_existing", **res}

        resolved = self.locator.locate(name)
        try:
            if resolved:
                if resolved.lower().startswith("explorer.exe "):
                    subprocess.Popen(shlex.split(resolved, posix=False))
                else:
                    subprocess.Popen([resolved])
            elif sys.platform == "win32":
                os.startfile(name)
            else:
                return {"success": False, "error": f"Could not locate '{name}'."}
        except Exception as exc:
            return {"success": False, "error": f"Failed to launch '{name}': {exc}"}

        deadline = time.monotonic() + 2.5
        while time.monotonic() < deadline:
            info = self._resolve_window_info(name)
            if info is not None:
                return {
                    "success": True,
                    "action": "launched",
                    "app": name,
                    "hwnd": info.hwnd,
                    "pid": info.owner.pid,
                    "start_time": info.owner.start_time,
                    "title": info.title,
                    "process": info.process,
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

    # ---- Freefall Numbered Element Table & Pattern Acting ------------------
    def list_ui_elements(
        self,
        window: str | int | None = None,
        max_elements: int = 60,
    ) -> dict[str, Any]:
        if sys.platform != "win32":
            return {"success": False, "error": "Windows UI Automation requires win32."}
        info = self._resolve_window_info(window)
        if info is None:
            return {"success": False, "error": f"No visible window found for '{window or 'active'}'."}
        refusal = refuse_private_target(info.process) if window and not is_active_window_target(str(window)) else None
        if refusal and info.process.lower() in ("applicationframehost.exe",):
            return {"success": False, "error": refusal}
        roots = self._target_root_hwnds(info.owner) or [info.core_hwnd]
        limit = max(1, min(MAX_ELEMENTS, int(max_elements)))
        try:
            table = self.uia.read_table(
                binding=info.owner,
                root_hwnds=roots,
                window_title=info.title,
                max_elements=limit,
            )
        except Exception as exc:
            return {"success": False, "error": f"UI element inspection failed: {exc}"}

        compact = [el.to_compact_dict() for el in table.elements.values()]
        return {
            "success": True,
            "table_id": table.table_id,
            "window_title": table.window_title,
            "process": info.process,
            "pid": info.owner.pid,
            "count": len(compact),
            "truncated": table.truncated,
            "elements": compact,
            "lines": table.to_lines(limit=limit),
        }

    def act_element(
        self,
        element_id: int,
        action: str = "press",
        text: str = "",
        mode: str = "auto",
    ) -> dict[str, Any]:
        m = (mode or "auto").strip().lower()
        background = m != "drive"
        return self.uia.act_element(element_id=int(element_id), action=action, text=text, background=background)

    # ---- Unified Click, Scroll, Drag, Type, Keys ---------------------------
    def click(
        self,
        target: str | None = None,
        element_id: int | None = None,
        x: int | None = None,
        y: int | None = None,
        button: str = "left",
        double: bool = False,
        window: str | int | None = None,
        mode: str = "auto",
    ) -> dict[str, Any]:
        m = (mode or "auto").strip().lower()
        ensure_dpi_aware()

        # 1. Numbered element act (#N) — pattern-first, no cursor hijack
        if element_id is not None and not double and (button or "left").lower() == "left":
            return self.act_element(element_id=int(element_id), action="press", mode=m)

        # 2. Direct coordinate click
        if x is not None and y is not None:
            if m == "background":
                info = self._resolve_window_info(window)
                if info is None:
                    return {"success": False, "error": f"No visible window found for '{window or 'active'}'."}
                return self.bg_input.click_at(int(x), int(y), info.owner, button=button, double=double)
            if window is not None:
                focus_res = self.focus_window(window)
                if not focus_res.get("success"):
                    return focus_res
            return self.drive_input.click(int(x), int(y), button=button, double=double)

        # 3. Label target — read/search ElementTable, prefer UIA pattern before cursor click
        label = (target or "").strip()
        if not label:
            return {"success": False, "error": "Provide element_id, target control name, or x/y coordinates."}

        info = self._resolve_window_info(window)
        if info is None:
            return {"success": False, "error": f"No visible window found for '{window or 'active'}'."}
        roots = self._target_root_hwnds(info.owner) or [info.core_hwnd]
        table = self.uia.read_table(binding=info.owner, root_hwnds=roots, window_title=info.title, max_elements=MAX_ELEMENTS)

        norm_target = _normalize_label(label)
        enabled_els = [el for el in table.elements.values() if el.enabled and el.role != "password"]
        exact = [el for el in enabled_els if _normalize_label(el.title or el.label or el.id) == norm_target]
        partial = [el for el in enabled_els if norm_target in _normalize_label(el.title or el.label or el.id)]
        matches = exact or partial
        if not matches:
            return {"success": False, "error": f"Control '{label}' not found in '{info.title}'."}
        chosen = matches[0]

        if not double and (button or "left").lower() == "left":
            pat_res = self.act_element(chosen.n, action="press", mode=m)
            if pat_res.get("success"):
                return {**pat_res, "target": chosen.title or label}
            if m == "background" and str(pat_res.get("error", "")).startswith(("background_focus", "bad_command")):
                cx, cy = chosen.center
                return self.bg_input.click_at(cx, cy, info.owner, button=button, double=double)

        cx, cy = chosen.center
        if m == "background":
            return self.bg_input.click_at(cx, cy, info.owner, button=button, double=double)
        self.focus_window(info.hwnd)
        res = self.drive_input.click(cx, cy, button=button, double=double)
        if res.get("success"):
            res["target"] = chosen.title or label
            res["id"] = chosen.n
            res["role"] = chosen.role
        return res

    def scroll(
        self,
        x: int | None = None,
        y: int | None = None,
        dx: int = 0,
        dy: int = 0,
        window: str | int | None = None,
        mode: str = "auto",
    ) -> dict[str, Any]:
        m = (mode or "auto").strip().lower()
        info = self._resolve_window_info(window)
        if x is None or y is None:
            if info is None:
                return {"success": False, "error": "Provide x/y coordinates or an open target window."}
            rx, ry, rw, rh = info.rect
            x = int(rx + rw / 2)
            y = int(ry + rh / 2)
        if m == "background":
            if info is None:
                return {"success": False, "error": "Background scroll requires a target window."}
            return self.bg_input.scroll_at(int(x), int(y), info.owner, dx=dx, dy=dy)
        if window is not None and info is not None:
            focus_hwnd(info.hwnd)
        return self.drive_input.scroll(int(x), int(y), dx=dx, dy=dy)

    def drag(
        self,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        button: str = "left",
        steps: int = 8,
        window: str | int | None = None,
    ) -> dict[str, Any]:
        if window is not None:
            focus_res = self.focus_window(window)
            if not focus_res.get("success"):
                return focus_res
        return self.drive_input.drag(int(x1), int(y1), int(x2), int(y2), button=button, steps=steps)

    def press_keys(
        self,
        keys: str,
        window: str | int | None = None,
        mode: str = "auto",
    ) -> dict[str, Any]:
        combo = (keys or "").strip()
        if not combo:
            return {"success": False, "error": "keys is required."}
        m = (mode or "auto").strip().lower()
        parsed, err = resolve_key_combo(combo)
        if err:
            return {"success": False, "error": err}
        if m == "background":
            if is_modifier_combo(parsed):
                return {"success": False, "error": "bad_command: shortcuts with modifiers need drive mode on Windows."}
            info = self._resolve_window_info(window)
            if info is None:
                return {"success": False, "error": f"No visible window found for '{window or 'active'}'."}
            vk, ext = parsed[0]
            return self.bg_input.press_plain_key(vk, ext, info.core_hwnd, info.owner)
        if window is not None:
            focus_res = self.focus_window(window)
            if not focus_res.get("success"):
                return focus_res
        return self.drive_input.press_keys(combo)

    def type_text(
        self,
        text: str,
        window: str | int | None = None,
        clear_first: bool = False,
        press_enter: bool = False,
        mode: str = "auto",
    ) -> dict[str, Any]:
        m = (mode or "auto").strip().lower()
        content = str(text or "")

        if m == "background" or (m == "auto" and window is not None and not clear_first):
            info = self._resolve_window_info(window)
            if info is not None and not info.active and not clear_first:
                bg_res = self.bg_input.type_text(content, info.core_hwnd, info.owner, press_enter=press_enter)
                if bg_res.get("success") or m == "background":
                    return bg_res

        if window is not None:
            focus_res = self.focus_window(window)
            if not focus_res.get("success"):
                return focus_res
        if clear_first:
            self.drive_input.press_keys("ctrl+a")
            self.drive_input.press_keys("backspace")
        return self.drive_input.type_text(content, press_enter=press_enter)

    # ---- Capture & Clipboard -----------------------------------------------
    def capture_screen(
        self,
        target: Optional[str] = None,
        region: Optional[str] = None,
        max_dim: int = ScreenCapture.DEFAULT_MAX_DIM,
        quality: int = ScreenCapture.DEFAULT_QUALITY,
    ) -> dict[str, Any]:
        return self.capture.capture_screen(target=target, region=region, max_dim=max_dim, quality=quality)

    def get_clipboard(self) -> dict[str, Any]:
        return get_clipboard()

    def set_clipboard(self, text: str) -> dict[str, Any]:
        return set_clipboard(text)

    def clipboard(self, action: str = "get", text: str | None = None) -> dict[str, Any]:
        return _clipboard_op(action=action, text=text)


_default_engine = DesktopEngine()


def capture_screen(
    target: Optional[str] = None,
    region: Optional[str] = None,
    max_dim: int = ScreenCapture.DEFAULT_MAX_DIM,
    quality: int = ScreenCapture.DEFAULT_QUALITY,
) -> dict[str, Any]:
    return _default_engine.capture_screen(target=target, region=region, max_dim=max_dim, quality=quality)
