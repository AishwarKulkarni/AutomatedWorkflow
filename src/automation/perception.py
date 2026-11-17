"""Desktop Perception Module for Notch Autonomous Desktop Co-Working Agent.

Provides dual-perception visual awareness of running desktop applications:
1. Native Windows OCR (`read_screen_ocr`) for fast text scraping across target
   application windows or specific regions.
2. Compressed multimodal screenshot capture (`capture_screen`) passed directly
   to Claude 3.5 Sonnet's vision model for reasoning over non-text GUI elements,
   button layouts, icons, and dialogues.
"""

from __future__ import annotations

import base64
import ctypes
import io
import json
import logging
import os
import re
import sys
from typing import Any, Dict, List, Optional, Tuple, Union

try:
    from PIL import Image, ImageGrab
except ImportError:
    Image = None  # type: ignore
    ImageGrab = None  # type: ignore

try:
    from automation.action_controller import ActionController
except ImportError:
    try:
        from src.automation.action_controller import ActionController  # type: ignore
    except ImportError:
        ActionController = None  # type: ignore

logger = logging.getLogger(__name__)


class DesktopPerception:
    """Encapsulates screen OCR text extraction and compressed multimodal capture."""

    DEFAULT_MAX_DIM = 1280
    DEFAULT_QUALITY = 80

    def __init__(self, action_controller: Optional[Any] = None):
        self.action_controller = action_controller

    def _normalize_region(self, region: Optional[str]) -> Optional[str]:
        """Normalizes region aliases (e.g. 'chat_panel' -> 'right:35%')."""
        if not region:
            return None
        norm = region.strip()
        if norm.lower() == "chat_panel":
            return "right:35%"
        return norm

    def _parse_region_crop(
        self, region: Optional[str], width: int, height: int
    ) -> Optional[Tuple[int, int, int, int]]:
        """Calculates (left, top, right, bottom) pixel coordinates from region specifier."""
        if not region:
            return None

        norm = self._normalize_region(region)
        if not norm:
            return None

        # 1. Directional percentage (e.g. 'right:35%', 'left:30%', 'top:25%', 'bottom:50%')
        dir_match = re.match(
            r"^(right|left|top|bottom)\s*[:=_-]?\s*(\d+(?:\.\d+)?)%?$", norm, re.IGNORECASE
        )
        if dir_match:
            side = dir_match.group(1).lower()
            pct = float(dir_match.group(2))
            if pct > 1.0:
                pct = pct / 100.0
            pct = max(0.01, min(1.0, pct))

            if side == "right":
                w = max(1, int(round(width * pct)))
                return (max(0, width - w), 0, width, height)
            if side == "left":
                w = max(1, int(round(width * pct)))
                return (0, 0, min(width, w), height)
            if side == "top":
                h = max(1, int(round(height * pct)))
                return (0, 0, width, min(height, h))
            if side == "bottom":
                h = max(1, int(round(height * pct)))
                return (0, max(0, height - h), width, height)

        # 2. Coordinate rect (e.g. '[100, 200, 400, 300]' or '100, 200, 400, 300')
        rect_match = re.match(
            r"^\s*\[?\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\]?\s*$", norm
        )
        if rect_match:
            x = int(rect_match.group(1))
            y = int(rect_match.group(2))
            w = int(rect_match.group(3))
            h = int(rect_match.group(4))

            left = max(0, min(width - 1, x))
            top = max(0, min(height - 1, y))
            right = max(left + 1, min(width, left + w))
            bottom = max(top + 1, min(height, top + h))
            return (left, top, right, bottom)

        return None

    def _get_window_bounds(
        self, target_app: Optional[str] = None
    ) -> Optional[Tuple[int, int, int, int]]:
        """Resolves screen bounds (left, top, right, bottom) for a target window on Windows."""
        if sys.platform != "win32":
            return None

        try:
            user32 = ctypes.windll.user32
            hwnd = None

            if not target_app or target_app in ("A", "active", "foreground"):
                hwnd = user32.GetForegroundWindow()
            else:
                target_clean = target_app.lower()
                if "ahk_exe" in target_clean:
                    target_clean = target_clean.split("ahk_exe")[-1].strip()
                if target_clean.startswith("app_"):
                    target_clean = target_clean[4:]

                found_hwnd = None

                def enum_proc(h, extra):
                    nonlocal found_hwnd
                    if not user32.IsWindowVisible(h):
                        return True
                    length = user32.GetWindowTextLengthW(h)
                    if length > 0:
                        buf = ctypes.create_unicode_buffer(length + 1)
                        user32.GetWindowTextW(h, buf, length + 1)
                        title = buf.value.lower()
                        if target_clean in title:
                            found_hwnd = h
                            return False
                    return True

                enum_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
                user32.EnumWindows(enum_type(enum_proc), 0)
                hwnd = found_hwnd

                if not hwnd:
                    hwnd = user32.GetForegroundWindow()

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
            logger.debug(f"Window bounds lookup exception: {err}")

        return None

    def read_screen_ocr(
        self, target_app: Optional[str] = None, region: Optional[str] = None
    ) -> Dict[str, Any]:
        """Extracts visible text from target window or region via native Windows OCR."""
        norm_region = self._normalize_region(region)

        # 1. Delegate to ActionController if available
        if self.action_controller is not None:
            args = [norm_region] if norm_region else []
            res = self.action_controller.execute_action("ReadWindowText", args, target_app)
            if res.get("success", False):
                return {
                    "success": True,
                    "text": res.get("output", "").strip(),
                    "target_app": target_app,
                    "region": norm_region,
                }
            return {
                "success": False,
                "text": "",
                "error": res.get("error", "ActionController OCR failed"),
                "target_app": target_app,
                "region": norm_region,
            }

        # 2. If ActionController is not provided, attempt to instantiate default ActionController
        if ActionController is not None:
            try:
                ctrl = ActionController()
                args = [norm_region] if norm_region else []
                res = ctrl.execute_action("ReadWindowText", args, target_app)
                if res.get("success", False):
                    return {
                        "success": True,
                        "text": res.get("output", "").strip(),
                        "target_app": target_app,
                        "region": norm_region,
                    }
                return {
                    "success": False,
                    "text": "",
                    "error": res.get("error", "ActionController OCR execution failed"),
                    "target_app": target_app,
                    "region": norm_region,
                }
            except Exception as e:
                logger.debug(f"Default ActionController fallback failed: {e}")

        return {
            "success": False,
            "text": "",
            "error": "No ActionController or Windows OCR backend available",
            "target_app": target_app,
            "region": norm_region,
        }

    def capture_screen(
        self,
        target_app: Optional[str] = None,
        region: Optional[str] = None,
        max_dim: int = DEFAULT_MAX_DIM,
        quality: int = DEFAULT_QUALITY,
    ) -> Dict[str, Any]:
        """Captures active-window or full-screen snapshot, resizes, and encodes to base64 JPEG."""
        if ImageGrab is None or Image is None:
            return {
                "success": False,
                "error": "Pillow (PIL) library is not installed",
                "target_app": target_app,
                "region": region,
            }

        norm_region = self._normalize_region(region)
        img: Optional[Any] = None
        buffer: Optional[io.BytesIO] = None

        try:
            # 1. Determine bounding box for target_app if available
            win_bounds = self._get_window_bounds(target_app)
            if win_bounds:
                try:
                    img = ImageGrab.grab(bbox=win_bounds)
                except Exception:
                    img = ImageGrab.grab()
            else:
                img = ImageGrab.grab()

            if img is None:
                return {
                    "success": False,
                    "error": "ImageGrab returned None",
                    "target_app": target_app,
                    "region": norm_region,
                }

            # 2. Crop to region if specified
            w, h = img.size
            crop_box = self._parse_region_crop(norm_region, w, h)
            if crop_box:
                cropped = img.crop(crop_box)
                img.close()
                img = cropped

            # 3. Rescale if max dimension exceeds limit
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

            # 4. Convert to RGB for clean JPEG compression
            if img.mode not in ("RGB", "L"):
                rgb_img = img.convert("RGB")
                img.close()
                img = rgb_img

            # 5. Compress to memory buffer and base64 encode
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
            logger.exception(f"Screen capture failed: {err}")
            return {
                "success": False,
                "error": f"Screen capture failed: {str(err)}",
                "target_app": target_app,
                "region": norm_region,
            }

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


# Standalone function interfaces
_default_perception = DesktopPerception()


def read_screen_ocr(
    target_app: Optional[str] = None,
    region: Optional[str] = None,
    action_controller: Optional[Any] = None,
) -> Dict[str, Any]:
    """Extracts visible text via native Windows OCR."""
    if action_controller is not None:
        p = DesktopPerception(action_controller=action_controller)
        return p.read_screen_ocr(target_app=target_app, region=region)
    return _default_perception.read_screen_ocr(target_app=target_app, region=region)


def capture_screen(
    target_app: Optional[str] = None,
    region: Optional[str] = None,
    max_dim: int = DesktopPerception.DEFAULT_MAX_DIM,
    quality: int = DesktopPerception.DEFAULT_QUALITY,
    action_controller: Optional[Any] = None,
) -> Dict[str, Any]:
    """Captures and encodes a compressed screenshot snapshot."""
    if action_controller is not None:
        p = DesktopPerception(action_controller=action_controller)
        return p.capture_screen(target_app=target_app, region=region, max_dim=max_dim, quality=quality)
    return _default_perception.capture_screen(
        target_app=target_app, region=region, max_dim=max_dim, quality=quality
    )
