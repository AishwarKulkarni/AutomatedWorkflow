"""Offline Windows 11 WinRT OCR (Windows.Media.Ocr) — point/label-only, secondary to UIA."""

from __future__ import annotations

import asyncio
import sys
from dataclasses import dataclass
from typing import Callable, Sequence

from drivers.base import ScreenFrame, UiaControl


@dataclass(frozen=True)
class OcrWord:
    text: str
    x: int  # normalized 0..1000
    y: int
    w: int
    h: int


def match_unique_ocr_label(words: Sequence[OcrWord], query: str) -> UiaControl | None:
    """Match an exact unique label from OCR words. Returns a point/label-only marker."""
    needle = " ".join((query or "").strip().lower().split())
    if len(needle) < 2:
        return None
    hits = [w for w in words if " ".join(w.text.strip().lower().split()) == needle]
    if len(hits) != 1:
        return None
    hit = hits[0]
    return UiaControl(
        control_id="",  # Empty ID signals OCR-only (never clickable without Guard verification)
        role="ocr_label",
        name=hit.text.strip(),
        x=hit.x,
        y=hit.y,
        w=hit.w,
        h=hit.h,
    )


def _recognize_frame_winrt(frame: ScreenFrame) -> list[OcrWord]:
    """Run offline Windows 11 Windows.Media.Ocr against an RGB ScreenFrame."""
    if sys.platform != "win32" or frame.width <= 0 or frame.height <= 0 or not frame.rgb:
        return []
    try:
        from PIL import Image
        from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap  # type: ignore[import-untyped]
        from winrt.windows.media.ocr import OcrEngine  # type: ignore[import-untyped]
        from winrt.windows.storage.streams import DataWriter  # type: ignore[import-untyped]
    except Exception:
        return []

    engine = OcrEngine.try_create_from_user_profile_languages()
    if engine is None:
        return []

    # Convert RGB -> BGRA8 buffer expected by WinRT SoftwareBitmap
    rgba = Image.frombytes("RGB", (frame.width, frame.height), frame.rgb).convert("RGBA")
    r, g, b, a = rgba.split()
    bgra = Image.merge("RGBA", (b, g, r, a)).tobytes()

    async def _run() -> list[OcrWord]:
        writer = DataWriter()
        writer.write_bytes(bgra)
        ibuf = writer.detach_buffer()
        bmp = SoftwareBitmap.create_copy_from_buffer(
            ibuf, BitmapPixelFormat.BGRA8, frame.width, frame.height
        )
        result = await engine.recognize_async(bmp)
        words: list[OcrWord] = []
        sw, sh = float(frame.width), float(frame.height)
        for line in result.lines:
            for w in line.words:
                rect = w.bounding_rect
                nx = max(0, min(1000, round((rect.x / sw) * 1000.0)))
                ny = max(0, min(1000, round((rect.y / sh) * 1000.0)))
                nw = max(1, min(1000 - nx, round((rect.width / sw) * 1000.0)))
                nh = max(1, min(1000 - ny, round((rect.height / sh) * 1000.0)))
                words.append(OcrWord(text=w.text, x=nx, y=ny, w=nw, h=nh))
        return words

    try:
        return asyncio.run(_run())
    except Exception:
        return []


class WinRtOcr:
    """Offline Windows 11 OCR adapter; gracefully unavailable when WinRT bindings are absent."""

    def __init__(
        self,
        backend: Callable[[], Sequence[OcrWord]] | None = None,
        *,
        frame_provider: Callable[[], ScreenFrame] | None = None,
    ) -> None:
        self._backend = backend
        self._frame_provider = frame_provider

    @property
    def available(self) -> bool:
        if self._backend is not None:
            return True
        if sys.platform != "win32":
            return False
        try:
            import winrt.windows.media.ocr  # type: ignore[import-untyped]  # noqa: F401

            return True
        except Exception:
            return False

    def find_label(self, query: str) -> UiaControl | None:
        if self._backend is not None:
            return match_unique_ocr_label(self._backend(), query)
        if not self.available or self._frame_provider is None:
            return None
        words = _recognize_frame_winrt(self._frame_provider())
        return match_unique_ocr_label(words, query)
