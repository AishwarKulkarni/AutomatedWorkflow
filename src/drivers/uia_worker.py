"""Dedicated persistent out-of-process Python IUIAutomation worker (ADR-0003).

Security invariants:
- Runs out-of-process with scrubbed env (*_API_KEY stripped) so hung apps can be killed cleanly.
- Calls SetProcessDpiAwarenessContext(PER_MONITOR_AWARE_V2) before COM init.
- Excludes Edit, ComboBox, Spinner, IsPassword, and IsOffscreen controls.
- Returns opaque 64-hex SHA-256 element IDs derived from RuntimeId + per-process secret salt.
- Uses two-phase InvokePattern handshake ('prepare' -> 'invoke') with zero fallback clicks.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import subprocess
import sys
from pathlib import Path
import threading
import time
from typing import Any

if __package__ in (None, ""):
    # Direct isolated execution does not inherit the application's sys.path.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from drivers.base import InvokeResult, UiaControl

ALLOWED_ROLES = frozenset({"button", "link", "tab", "radio", "checkbox", "menuitem", "switch"})
EXCLUDED_CONTROL_TYPES = frozenset({"edit", "combobox", "spinner", "document"})
MAX_SCANNED_CONTROLS = 128
MAX_RETURNED_CONTROLS = 48
PER_MONITOR_AWARE_V2 = -4


def make_opaque_control_id(runtime_id: str, salt: bytes) -> str:
    """Hash a raw UIA RuntimeId with a per-process secret salt into a 64-hex opaque ID."""
    return hashlib.sha256(salt + b":" + runtime_id.encode("utf-8", errors="replace")).hexdigest()


def filter_and_normalize_control(
    raw: dict[str, Any],
    *,
    screen_w: int,
    screen_h: int,
    salt: bytes,
) -> UiaControl | None:
    """Apply strict UIA exclusion rules and return an opaque normalized UiaControl or None."""
    if raw.get("is_password") or raw.get("is_offscreen"):
        return None
    role = str(raw.get("role") or "").strip().lower()
    role = {"hyperlink": "link", "tabitem": "tab", "radiobutton": "radio"}.get(role, role)
    if role in EXCLUDED_CONTROL_TYPES or role not in ALLOWED_ROLES:
        return None
    runtime_id = str(raw.get("runtime_id") or "")
    if not runtime_id:
        return None
    rect = raw.get("rect")
    if not isinstance(rect, (list, tuple)) or len(rect) != 4:
        return None
    left, top, right, bottom = (int(v) for v in rect)
    if right <= left or bottom <= top or screen_w <= 0 or screen_h <= 0:
        return None

    x = max(0, min(1000, round((left / screen_w) * 1000)))
    y = max(0, min(1000, round((top / screen_h) * 1000)))
    w = max(1, min(1000 - x, round(((right - left) / screen_w) * 1000)))
    h = max(1, min(1000 - y, round(((bottom - top) / screen_h) * 1000)))
    name = " ".join(str(raw.get("name") or "").split())[:120]
    return UiaControl(
        control_id=make_opaque_control_id(runtime_id, salt),
        role=role,
        name=name,
        x=x,
        y=y,
        w=w,
        h=h,
    )


def _scrubbed_worker_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if not k.upper().endswith("_API_KEY")}


class UiaWorkerClient:
    """Parent-side client managing the killable persistent UIA worker subprocess."""

    def __init__(self, *, timeout_s: float = 1.85) -> None:
        self._timeout_s = timeout_s
        self._proc: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()

    def start(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            return
        self._proc = subprocess.Popen(
            [str(Path(sys.executable).with_name("NotchCLI.exe")), "--uia-worker"] if getattr(sys, "frozen", False) else
            [sys.executable, "-I", "-B", str(Path(__file__).resolve())],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            shell=False,
            env=_scrubbed_worker_env(),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    def stop(self) -> None:
        with self._lock:
            self._kill_locked()

    def _kill_locked(self) -> None:
        if self._proc is None:
            return
        try:
            self._proc.kill()
            self._proc.wait(timeout=1.0)
        except Exception:
            pass
        finally:
            self._proc = None

    def _rpc(self, payload: dict[str, Any]) -> dict[str, Any] | None:
        with self._lock:
            self.start()
            proc = self._proc
            if proc is None or proc.stdin is None or proc.stdout is None:
                return None
            result: dict[str, Any] = {}
            done = threading.Event()

            def _exchange() -> None:
                try:
                    proc.stdin.write(json.dumps(payload) + "\n")
                    proc.stdin.flush()
                    line = proc.stdout.readline()
                    if line:
                        result["data"] = json.loads(line)
                except Exception as exc:
                    result["error"] = str(exc)
                finally:
                    done.set()

            t = threading.Thread(target=_exchange, daemon=True)
            t.start()
            if not done.wait(self._timeout_s):
                # Hard kill hung worker process; never send fallback clicks
                self._kill_locked()
                return None
            return result.get("data")

    def list_controls(self, hwnd: int) -> list[UiaControl]:
        resp = self._rpc({"cmd": "list", "hwnd": int(hwnd)})
        if not resp or not resp.get("ok"):
            return []
        out: list[UiaControl] = []
        for item in resp.get("controls", [])[:MAX_RETURNED_CONTROLS]:
            out.append(
                UiaControl(
                    control_id=str(item["id"]),
                    role=str(item["role"]),
                    name=str(item["name"]),
                    x=int(item["x"]),
                    y=int(item["y"]),
                    w=int(item["w"]),
                    h=int(item["h"]),
                )
            )
        return out

    def invoke_control(self, control_id: str) -> InvokeResult:
        # Two-phase handshake: prepare then explicit invoke
        prep = self._rpc({"cmd": "prepare", "id": control_id})
        if not prep or not prep.get("ok"):
            return InvokeResult(ok=False, error=(prep or {}).get("error", "Control no longer available."))
        token = str(prep.get("token") or "")
        if not token:
            return InvokeResult(ok=False, error="Invalid prepare token.")
        resp = self._rpc({"cmd": "invoke", "id": control_id, "token": token})
        if resp is None:
            # Ambiguous timeout — NEVER retry automatically or fall back to click
            return InvokeResult(ok=False, ambiguous=True, error="UIA invoke timed out; not retried.")
        if not resp.get("ok"):
            return InvokeResult(ok=False, error=str(resp.get("error") or "Invoke failed."))
        return InvokeResult(ok=True)


def _worker_main() -> None:
    """Out-of-process worker loop running on Windows COM MTA with PER_MONITOR_AWARE_V2."""
    salt = secrets.token_bytes(32)
    cached_elements: dict[str, Any] = {}
    prepared_tokens: dict[str, tuple[str, float]] = {}

    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(PER_MONITOR_AWARE_V2))
        except Exception:
            pass

    auto = None
    if sys.platform == "win32":
        try:
            sys.coinit_flags = 0  # Import comtypes directly into an MTA worker.
            import comtypes

            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
            import uiautomation as auto_mod  # type: ignore[import-untyped]

            auto = auto_mod
        except Exception:
            auto = None

    def _reply(obj: dict[str, Any]) -> None:
        sys.stdout.write(json.dumps(obj) + "\n")
        sys.stdout.flush()

    for line in sys.stdin:
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            _reply({"ok": False, "error": "bad json"})
            continue

        cmd = req.get("cmd")
        if cmd == "ping":
            _reply({"ok": auto is not None})
        elif cmd == "list":
            if auto is None:
                _reply({"ok": True, "controls": []})
                continue
            try:
                import ctypes

                sw = int(ctypes.windll.user32.GetSystemMetrics(0))
                sh = int(ctypes.windll.user32.GetSystemMetrics(1))
                hwnd = int(req.get("hwnd") or 0)
                root = auto.ControlFromHandle(hwnd) if hwnd else auto.GetFocusedControl()
                cached_elements.clear()
                prepared_tokens.clear()
                controls: list[dict[str, Any]] = []
                queue = [root]
                scanned = 0
                while queue and scanned < MAX_SCANNED_CONTROLS and len(controls) < MAX_RETURNED_CONTROLS:
                    el = queue.pop(0)
                    scanned += 1
                    try:
                        role = str(el.ControlTypeName or "").replace("Control", "").lower()
                        rect_obj = el.BoundingRectangle
                        raw = {
                            "role": role,
                            "name": el.Name or "",
                            "is_password": bool(getattr(el, "IsPassword", False)),
                            "is_offscreen": bool(getattr(el, "IsOffscreen", False)),
                            "runtime_id": ",".join(str(x) for x in (el.GetRuntimeId() or ())),
                            "rect": (rect_obj.left, rect_obj.top, rect_obj.right, rect_obj.bottom),
                        }
                        ctrl = filter_and_normalize_control(raw, screen_w=sw, screen_h=sh, salt=salt)
                        if ctrl is not None:
                            cached_elements[ctrl.control_id] = el
                            controls.append(
                                {
                                    "id": ctrl.control_id,
                                    "role": ctrl.role,
                                    "name": ctrl.name,
                                    "x": ctrl.x,
                                    "y": ctrl.y,
                                    "w": ctrl.w,
                                    "h": ctrl.h,
                                }
                            )
                        for child in el.GetChildren() or ():
                            queue.append(child)
                    except Exception:
                        continue
                _reply({"ok": True, "controls": controls})
            except Exception as exc:
                _reply({"ok": False, "error": str(exc)})
        elif cmd == "prepare":
            cid = str(req.get("id") or "")
            if cid not in cached_elements:
                _reply({"ok": False, "error": "stale control id"})
                continue
            token = secrets.token_hex(16)
            prepared_tokens[cid] = (token, time.monotonic() + 30.0)
            _reply({"ok": True, "token": token})
        elif cmd == "invoke":
            cid = str(req.get("id") or "")
            token = str(req.get("token") or "")
            entry = prepared_tokens.pop(cid, None)
            el = cached_elements.pop(cid, None)
            if entry is None or el is None or entry[0] != token or time.monotonic() > entry[1]:
                _reply({"ok": False, "error": "invalid or expired invoke token"})
                continue
            try:
                pattern = el.GetInvokePattern()
                if pattern is None:
                    _reply({"ok": False, "error": "control does not support InvokePattern"})
                    continue
                pattern.Invoke()
                _reply({"ok": True})
            except Exception as exc:
                _reply({"ok": False, "error": str(exc)})
        else:
            _reply({"ok": False, "error": "unknown command"})


if __name__ == "__main__":
    _worker_main()
