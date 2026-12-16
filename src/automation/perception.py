"""On-demand desktop and window screenshot capture for Notch."""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes
import io
import logging
import sys
from typing import Any, Optional, Tuple

try:
    from PIL import Image, ImageGrab
except ImportError:
    Image = None  # type: ignore
    ImageGrab = None  # type: ignore

from automation.app_locator import AppLocator, is_active_window_target
from automation.desktop import DesktopAutomation, _per_monitor_dpi
from config import normalize_region, parse_region_crop

logger = logging.getLogger(__name__)


def _capture_error(
    error: str,
    target: Optional[str] = None,
    region: Optional[str] = None,
) -> dict[str, Any]:
    return {
        "success": False,
        "error": error,
        "target": target,
        "region": region,
    }


class DesktopPerception:
    """Captures compressed JPEG screenshots of the full screen, active window, or target window."""

    DEFAULT_MAX_DIM = 1280
    DEFAULT_QUALITY = 80

    def __init__(self, locator: Optional[AppLocator] = None):
        self.locator = locator if locator is not None else AppLocator()
        self._desktop = DesktopAutomation(locator=self.locator)

    def _get_window_bounds(self, target: Optional[str] = None) -> Optional[Tuple[int, int, int, int]]:
        if sys.platform != "win32":
            return None
        if target and target.strip().lower() in ("screen", "full", "desktop", "all"):
            return None

        try:
            with _per_monitor_dpi():
                user32 = ctypes.windll.user32
                hwnd = (
                    int(user32.GetForegroundWindow() or 0)
                    if (not target or is_active_window_target(target))
                    else self._desktop._find_window_hwnd(target)
                )
                if not hwnd:
                    return None

                dwmapi = ctypes.windll.dwmapi
                rect = ctypes.wintypes.RECT()
                if dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(rect), ctypes.sizeof(rect)) == 0:
                    return (rect.left, rect.top, rect.right, rect.bottom)

                if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                    return (rect.left, rect.top, rect.right, rect.bottom)
        except Exception as err:
            logger.debug("Window bounds lookup failed: %s", err)
        return None

    def capture_screen(
        self,
        target: Optional[str] = None,
        region: Optional[str] = None,
        max_dim: int = DEFAULT_MAX_DIM,
        quality: int = DEFAULT_QUALITY,
    ) -> dict[str, Any]:
        """Captures active-window, target-window, or full-screen JPEG screenshot."""
        norm_region = normalize_region(region)
        if ImageGrab is None or Image is None:
            return _capture_error("Pillow (PIL) is not installed.", target=target, region=norm_region)

        img: Optional[Any] = None
        buffer: Optional[io.BytesIO] = None
        try:
            full_screen = bool(target and target.strip().lower() in ("screen", "full", "desktop", "all"))
            win_bounds = None if full_screen else self._get_window_bounds(target)
            if target and not full_screen and not is_active_window_target(target) and win_bounds is None:
                return _capture_error(
                    f"Target window for '{target}' is not currently open or visible.",
                    target=target,
                    region=norm_region,
                )

            with _per_monitor_dpi():
                img = ImageGrab.grab(bbox=win_bounds, all_screens=True) if win_bounds else ImageGrab.grab(all_screens=True)

            if img is None:
                return _capture_error("ImageGrab returned None.", target=target, region=norm_region)

            w, h = img.size
            crop_box = parse_region_crop(norm_region, w, h)
            if crop_box:
                cropped = img.crop(crop_box)
                img.close()
                img = cropped

            orig_w, orig_h = img.size
            new_w, new_h = orig_w, orig_h
            if max(orig_w, orig_h) > max_dim and max_dim > 0:
                scale = max_dim / max(orig_w, orig_h)
                new_w = max(1, round(orig_w * scale))
                new_h = max(1, round(orig_h * scale))
                resampling = getattr(Image, "Resampling", None)
                resample_filter = resampling.LANCZOS if resampling is not None else getattr(Image, "LANCZOS", 1)
                resized = img.resize((new_w, new_h), resample=resample_filter)
                img.close()
                img = resized

            if img.mode not in ("RGB", "L"):
                rgb_img = img.convert("RGB")
                img.close()
                img = rgb_img

            buffer = io.BytesIO()
            img.save(buffer, format="JPEG", quality=max(1, min(100, int(quality))), optimize=True)
            b64_data = base64.b64encode(buffer.getvalue()).decode("utf-8")

            return {
                "success": True,
                "width": new_w,
                "height": new_h,
                "format": "jpeg",
                "media_type": "image/jpeg",
                "image_b64": b64_data,
                "target": target or "active",
                "region": norm_region,
            }
        except Exception as err:
            logger.exception("Screen capture failed: %s", err)
            return _capture_error(f"Screen capture failed: {err}", target=target, region=norm_region)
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


def capture_screen(
    target: Optional[str] = None,
    region: Optional[str] = None,
    max_dim: int = DesktopPerception.DEFAULT_MAX_DIM,
    quality: int = DesktopPerception.DEFAULT_QUALITY,
) -> dict[str, Any]:
    return _default_perception.capture_screen(
        target=target,
        region=region,
        max_dim=max_dim,
        quality=quality,
    )
