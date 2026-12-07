"""Desktop Perception Module for Notch Autonomous Desktop Co-Working Agent.

Provides dual-perception visual awareness of running desktop applications:
1. Native Windows OCR (`read_screen_ocr`) for fast text scraping across target
   application windows or specific regions.
2. Compressed multimodal screenshot capture (`capture_screen`) for reasoning
   over non-text GUI elements, button layouts, icons, and dialogues.
"""

from __future__ import annotations

import base64
import ctypes
import io
import logging
import os
import sys
from typing import Any, Optional, Tuple

try:
    from PIL import Image, ImageGrab
except ImportError:
    Image = None  # type: ignore
    ImageGrab = None  # type: ignore

from automation.app_locator import AppLocator, is_active_window_target
from config import normalize_region, parse_region_crop

logger = logging.getLogger(__name__)


def _ocr_result(
    success: bool,
    text: str = "",
    target_app: Optional[str] = None,
    region: Optional[str] = None,
    error: Optional[str] = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "success": success,
        "text": text,
        "target_app": target_app,
        "region": region,
    }
    if error is not None:
        payload["error"] = error
    return payload


def _capture_error(
    error: str,
    target_app: Optional[str] = None,
    region: Optional[str] = None,
) -> dict[str, Any]:
    return {
        "success": False,
        "error": error,
        "target_app": target_app,
        "region": region,
    }


def _get_hwnd_process_name(user32: Any, hwnd: int) -> str:
    """Resolve lowercase executable basename (e.g. 'brave.exe') for a window handle."""
    try:
        import ctypes.wintypes

        pid = ctypes.wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return ""
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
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


class DesktopPerception:
    """Encapsulates screen OCR text extraction and compressed multimodal capture."""

    DEFAULT_MAX_DIM = 1280
    DEFAULT_QUALITY = 80

    def __init__(
        self,
        action_controller: Optional[Any] = None,
        locator: Optional[AppLocator] = None,
    ):
        self.action_controller = action_controller
        self.locator = locator if locator is not None else AppLocator()

    def _normalize_region(self, region: Optional[str]) -> Optional[str]:
        return normalize_region(region)

    def _parse_region_crop(
        self, region: Optional[str], width: int, height: int
    ) -> Optional[Tuple[int, int, int, int]]:
        return parse_region_crop(region, width, height)

    def _get_window_bounds(
        self, target_app: Optional[str] = None
    ) -> Optional[Tuple[int, int, int, int]]:
        """Resolves screen bounds (left, top, right, bottom) for a target window on Windows."""
        if sys.platform != "win32":
            return None

        try:
            user32 = ctypes.windll.user32
            hwnd = None

            if not target_app or is_active_window_target(target_app):
                hwnd = user32.GetForegroundWindow()
            else:
                target_spec = self.locator.find_target(target_app)
                win_title = target_spec.window_title if target_spec and target_spec.window_title else target_app
                expected_exe: Optional[str] = None
                expected_title: Optional[str] = None

                if win_title.lower().startswith("ahk_exe "):
                    expected_exe = win_title[8:].strip().lower()
                else:
                    expected_title = win_title.strip().lower()

                found_hwnd = None

                def enum_proc(h, _extra):
                    nonlocal found_hwnd
                    if not user32.IsWindowVisible(h):
                        return True
                    length = user32.GetWindowTextLengthW(h)
                    if length <= 0:
                        return True

                    if expected_exe:
                        if _get_hwnd_process_name(user32, h) == expected_exe:
                            found_hwnd = h
                            return False
                    elif expected_title:
                        buf = ctypes.create_unicode_buffer(length + 1)
                        user32.GetWindowTextW(h, buf, length + 1)
                        if expected_title in buf.value.lower():
                            found_hwnd = h
                            return False
                    return True

                enum_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
                user32.EnumWindows(enum_type(enum_proc), 0)
                hwnd = found_hwnd

            if not hwnd:
                return None

            try:
                import ctypes.wintypes

                dwmapi = ctypes.windll.dwmapi
                rect = ctypes.wintypes.RECT()
                DWMWA_EXTENDED_FRAME_BOUNDS = 9
                hr = dwmapi.DwmGetWindowAttribute(
                    hwnd,
                    DWMWA_EXTENDED_FRAME_BOUNDS,
                    ctypes.byref(rect),
                    ctypes.sizeof(rect),
                )
                if hr == 0:
                    return (rect.left, rect.top, rect.right, rect.bottom)
            except Exception:
                pass

            try:
                import ctypes.wintypes

                rect = ctypes.wintypes.RECT()
                if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                    return (rect.left, rect.top, rect.right, rect.bottom)
            except Exception:
                pass

        except Exception as err:
            logger.debug("Window bounds lookup exception: %s", err)

        return None

    def read_screen_ocr(
        self, target_app: Optional[str] = None, region: Optional[str] = None
    ) -> dict[str, Any]:
        """Extracts visible text from target window or region via native Windows OCR."""
        norm_region = self._normalize_region(region)

        if self.action_controller is None:
            return _ocr_result(
                False,
                target_app=target_app,
                region=norm_region,
                error="No ActionController or Windows OCR backend available",
            )

        args = [norm_region] if norm_region else []
        res = self.action_controller.execute_action("ReadWindowText", args, target_app)
        if res.get("success", False):
            return _ocr_result(
                True,
                text=str(res.get("output", "")).strip(),
                target_app=target_app,
                region=norm_region,
            )

        return _ocr_result(
            False,
            target_app=target_app,
            region=norm_region,
            error=str(res.get("error", "ActionController OCR failed")),
        )

    def capture_screen(
        self,
        target_app: Optional[str] = None,
        region: Optional[str] = None,
        max_dim: int = DEFAULT_MAX_DIM,
        quality: int = DEFAULT_QUALITY,
    ) -> dict[str, Any]:
        """Captures active-window or full-screen snapshot, resizes, and encodes to base64 JPEG."""
        norm_region = self._normalize_region(region)
        if ImageGrab is None or Image is None:
            return _capture_error(
                "Pillow (PIL) library is not installed",
                target_app=target_app,
                region=norm_region,
            )

        img: Optional[Any] = None
        buffer: Optional[io.BytesIO] = None

        try:
            win_bounds = self._get_window_bounds(target_app)
            if target_app and not is_active_window_target(target_app) and win_bounds is None:
                return _capture_error(
                    f"Target window for '{target_app}' is not currently open or visible.",
                    target_app=target_app,
                    region=norm_region,
                )

            if win_bounds:
                img = ImageGrab.grab(bbox=win_bounds, all_screens=True)
            else:
                img = ImageGrab.grab(all_screens=True)

            if img is None:
                return _capture_error("ImageGrab returned None", target_app=target_app, region=norm_region)

            w, h = img.size
            crop_box = self._parse_region_crop(norm_region, w, h)
            if crop_box:
                cropped = img.crop(crop_box)
                img.close()
                img = cropped

            orig_w, orig_h = img.size
            new_w, new_h = orig_w, orig_h
            if max(orig_w, orig_h) > max_dim and max_dim > 0:
                scale = max_dim / max(orig_w, orig_h)
                new_w = max(1, int(round(orig_w * scale)))
                new_h = max(1, int(round(orig_h * scale)))
                resample_filter = getattr(Image, "Resampling", Image).LANCZOS
                resized = img.resize((new_w, new_h), resample=resample_filter)
                img.close()
                img = resized

            if img.mode not in ("RGB", "L"):
                rgb_img = img.convert("RGB")
                img.close()
                img = rgb_img

            buffer = io.BytesIO()
            quality_clamped = max(1, min(100, int(quality)))
            img.save(buffer, format="JPEG", quality=quality_clamped, optimize=True)
            b64_data = base64.b64encode(buffer.getvalue()).decode("utf-8")

            return {
                "success": True,
                "width": new_w,
                "height": new_h,
                "format": "jpeg",
                "media_type": "image/jpeg",
                "image_b64": b64_data,
                "target_app": target_app,
                "region": norm_region,
            }

        except Exception as err:
            logger.exception("Screen capture failed: %s", err)
            return _capture_error(f"Screen capture failed: {err}", target_app=target_app, region=norm_region)

        finally:
            if buffer is not None:
                try:
                    buffer.close()
                except Exception:
                    pass
            if img is not None:
                try:
                    img.close()
                except Exception:
                    pass


_default_perception = DesktopPerception()


def read_screen_ocr(
    target_app: Optional[str] = None,
    region: Optional[str] = None,
    action_controller: Optional[Any] = None,
) -> dict[str, Any]:
    """Extracts visible text via native Windows OCR."""
    if action_controller is not None:
        return DesktopPerception(action_controller=action_controller).read_screen_ocr(
            target_app=target_app, region=region
        )
    return _default_perception.read_screen_ocr(target_app=target_app, region=region)


def capture_screen(
    target_app: Optional[str] = None,
    region: Optional[str] = None,
    max_dim: int = DesktopPerception.DEFAULT_MAX_DIM,
    quality: int = DesktopPerception.DEFAULT_QUALITY,
    action_controller: Optional[Any] = None,
) -> dict[str, Any]:
    """Captures and encodes a compressed screenshot snapshot."""
    if action_controller is not None:
        return DesktopPerception(action_controller=action_controller).capture_screen(
            target_app=target_app, region=region, max_dim=max_dim, quality=quality
        )
    return _default_perception.capture_screen(
        target_app=target_app, region=region, max_dim=max_dim, quality=quality
    )
