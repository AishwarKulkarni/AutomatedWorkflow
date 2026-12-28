"""Screen capture with password-manager blackout, long-edge fit, and ChangeGate.

Ported from Freefall (`privacy.rs`, `frame.rs`, `capture/gate.py`) while keeping
pure-Python single-process capture (`Pillow`).
"""

from __future__ import annotations

import base64
import io
import logging
import sys
import time
from typing import Any, Callable, Optional, Sequence

try:
    from PIL import Image, ImageChops, ImageDraw, ImageGrab, ImageStat
except ImportError:  # pragma: no cover
    Image = None  # type: ignore
    ImageChops = None  # type: ignore
    ImageDraw = None  # type: ignore
    ImageGrab = None  # type: ignore
    ImageStat = None  # type: ignore

from automation.win32 import (
    Rect,
    ensure_dpi_aware,
    get_password_manager_rects,
    get_window_bounds,
    rect_intersect,
)
from config import normalize_region, parse_region_crop

logger = logging.getLogger(__name__)

DEFAULT_MAX_DIM = 1280
DEFAULT_QUALITY = 80
THUMB_SIZE = (96, 60)
CELL_SIZE = 4
LOCAL_PER_THRESHOLD = 4.0
CARET_MAX_W = 4
CARET_MAX_H = 48


def fit_size(width: int, height: int, max_edge: int) -> tuple[int, int]:
    """Cap the longer edge to `max_edge`, keeping aspect ratio, never upscaling."""
    if width <= 0 or height <= 0 or max_edge <= 0:
        return (max(1, width), max(1, height))
    long_edge = max(width, height)
    if long_edge <= max_edge:
        return (width, height)
    scale = max_edge / long_edge
    return (max(1, round(width * scale)), max(1, round(height * scale)))


def black_out_image(img: Any, region: Rect, hide_rects: Sequence[Rect]) -> Any:
    """Black out password-manager rects (rounded outward) before JPEG encoding."""
    if not hide_rects or region[2] <= 0 or region[3] <= 0 or ImageDraw is None:
        return img
    width, height = img.size
    sx = width / region[2]
    sy = height / region[3]
    draw = ImageDraw.Draw(img)
    fill = (0, 0, 0) if img.mode in ("RGB", "RGBA") else 0
    for r in hide_rects:
        hit = rect_intersect(r, region)
        if hit is None:
            continue
        x, y, w, h = hit
        x0 = max(0, min(width, int((x - region[0]) * sx)))
        y0 = max(0, min(height, int((y - region[1]) * sy)))
        x1 = max(0, min(width, int(((x + w - region[0]) * sx) + 0.999999)))
        y1 = max(0, min(height, int(((y + h - region[1]) * sy) + 0.999999)))
        if x1 > x0 and y1 > y0:
            draw.rectangle((x0, y0, x1 - 1, y1 - 1), fill=fill)
    return img


def _moved_rect(a: Any, b: Any, level: float) -> list[int] | None:
    box = ImageChops.difference(a, b).point(lambda v: 255 if v > level else 0).getbbox()
    if box is None:
        return None
    return [box[0], box[1], box[2] - box[0], box[3] - box[1]]


class ChangeGate:
    """3-stage image change gate ported from Freefall `capture/gate.py`.

    1. Byte-exact grayscale equality -> unchanged.
    2. 96x60 thumbnail mean absolute difference >= threshold -> changed.
    3. 4x4 reduced cell max difference > 4*threshold -> changed (ignores blinking caret).
    """

    def __init__(self, threshold: float = 1.5, heartbeat_s: float = 2.0) -> None:
        self.threshold = threshold
        self.heartbeat_s = heartbeat_s
        self._last_thumb: Any = None
        self._last_gray: Any = None
        self._last_bytes: bytes | None = None
        self._last_cells: Any = None
        self._last_kept_t: float | None = None
        self.rect: list[int] = []

    def check(self, img: Any, t: float | None = None) -> tuple[bool, bool, float]:
        now = time.monotonic() if t is None else float(t)
        gray = img.convert("L")
        raw = gray.tobytes()
        same_size = self._last_gray is not None and self._last_gray.size == gray.size
        thumb = None
        cells = None
        rect: list[int] = []

        if same_size and self.threshold > 0 and raw == self._last_bytes:
            score, changed = 0.0, False
        else:
            thumb = gray.resize(THUMB_SIZE, Image.Resampling.BILINEAR)
            if self._last_thumb is None:
                score = 255.0
            else:
                score = float(ImageStat.Stat(ImageChops.difference(self._last_thumb, thumb)).mean[0])
            changed = (score >= self.threshold) or (not same_size)
            local = LOCAL_PER_THRESHOLD * self.threshold
            if changed:
                full = [0, 0, gray.width, gray.height]
                if not same_size:
                    rect = full
                else:
                    rect = _moved_rect(self._last_gray, gray, local) or ([] if raw == self._last_bytes else full)
            elif same_size:
                if self._last_cells is None:
                    self._last_cells = self._last_gray.reduce(CELL_SIZE)
                cells = gray.reduce(CELL_SIZE)
                if ImageChops.difference(self._last_cells, cells).getextrema()[1] > local:
                    r = _moved_rect(self._last_gray, gray, local)
                    is_caret = r is not None and r[2] <= CARET_MAX_W and r[3] <= CARET_MAX_H
                    changed = not is_caret
                    rect = r or []

        heartbeat = self._last_kept_t is None or (now - self._last_kept_t) >= self.heartbeat_s
        keep = changed or heartbeat
        if keep:
            if thumb is not None:
                self._last_thumb = thumb
                self._last_gray = gray
                self._last_bytes = raw
                self._last_cells = cells
            self._last_kept_t = now
        self.rect = rect if changed else []
        return (keep, changed, score)


def _capture_error(
    error: str,
    target: Optional[str] = None,
    region: Optional[str] = None,
) -> dict[str, Any]:
    return {"success": False, "error": error, "target": target, "region": region}


class ScreenCapture:
    """Captures JPEG screenshots with pre/post password-manager blackout and ChangeGate."""

    DEFAULT_MAX_DIM = DEFAULT_MAX_DIM
    DEFAULT_QUALITY = DEFAULT_QUALITY

    def __init__(
        self,
        find_hwnd_fn: Callable[[Optional[str]], int | None] | None = None,
        hide_password_managers: bool = True,
    ) -> None:
        self._find_hwnd = find_hwnd_fn
        self.hide_password_managers = hide_password_managers
        self._gate = ChangeGate()

    def capture_screen(
        self,
        target: Optional[str] = None,
        region: Optional[str] = None,
        max_dim: int = DEFAULT_MAX_DIM,
        quality: int = DEFAULT_QUALITY,
    ) -> dict[str, Any]:
        norm_region = normalize_region(region)
        if ImageGrab is None or Image is None:
            return _capture_error("Pillow (PIL) is not installed.", target=target, region=norm_region)

        img: Any = None
        buf: io.BytesIO | None = None
        try:
            full_screen = bool(target and target.strip().lower() in ("screen", "full", "desktop", "all"))
            bounds: tuple[int, int, int, int] | None = None
            if not full_screen and sys.platform == "win32":
                hwnd = self._find_hwnd(target) if self._find_hwnd else None
                if target and target.strip().lower() not in ("a", "active", "foreground", "current") and not hwnd:
                    return _capture_error(
                        f"Target window for '{target}' is not currently open or visible.",
                        target=target,
                        region=norm_region,
                    )
                if hwnd:
                    bounds = get_window_bounds(hwnd)
                    if bounds[2] <= bounds[0] or bounds[3] <= bounds[1]:
                        bounds = None

            ensure_dpi_aware()
            hide_before = get_password_manager_rects() if self.hide_password_managers else []
            img = ImageGrab.grab(bbox=bounds, all_screens=True) if bounds else ImageGrab.grab(all_screens=True)
            if img is None:
                return _capture_error("ImageGrab returned None.", target=target, region=norm_region)
            hide_after = get_password_manager_rects() if self.hide_password_managers else []

            if bounds:
                capture_region: Rect = (
                    float(bounds[0]),
                    float(bounds[1]),
                    float(bounds[2] - bounds[0]),
                    float(bounds[3] - bounds[1]),
                )
            else:
                capture_region = (0.0, 0.0, float(img.size[0]), float(img.size[1]))

            if hide_before or hide_after:
                img = black_out_image(img, capture_region, [*hide_before, *hide_after])

            crop_box = parse_region_crop(norm_region, img.size[0], img.size[1])
            if crop_box:
                cropped = img.crop(crop_box)
                img.close()
                img = cropped

            new_w, new_h = fit_size(img.size[0], img.size[1], max_dim)
            if (new_w, new_h) != img.size:
                resized = img.resize((new_w, new_h), resample=Image.Resampling.LANCZOS)
                img.close()
                img = resized

            if img.mode not in ("RGB", "L"):
                rgb = img.convert("RGB")
                img.close()
                img = rgb

            _, changed, diff_score = self._gate.check(img)

            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=max(1, min(100, int(quality))), optimize=True)
            b64_data = base64.b64encode(buf.getvalue()).decode("utf-8")
            return {
                "success": True,
                "width": new_w,
                "height": new_h,
                "format": "jpeg",
                "media_type": "image/jpeg",
                "image_b64": b64_data,
                "target": target or "active",
                "region": norm_region,
                "changed": changed,
                "diff_score": round(diff_score, 2),
                "changed_rect": list(self._gate.rect),
                "masked_vaults": len(hide_before) + len(hide_after),
            }
        except Exception as exc:
            logger.exception("Screen capture failed: %s", exc)
            return _capture_error(f"Screen capture failed: {exc}", target=target, region=norm_region)
        finally:
            if buf is not None:
                try:
                    buf.close()
                except Exception:
                    pass
            if img is not None:
                try:
                    img.close()
                except Exception:
                    pass
