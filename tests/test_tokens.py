from __future__ import annotations

import re
from pathlib import Path

from ui import tokens


def _luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4))

    def lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def _contrast_ratio(fg: str, bg: str) -> float:
    l1, l2 = sorted((_luminance(fg), _luminance(bg)), reverse=True)
    return (l1 + 0.05) / (l2 + 0.05)


def test_no_legacy_mint_and_minimum_type_scale():
    tokens_path = Path(__file__).resolve().parent.parent / "src" / "ui" / "tokens.py"
    raw = tokens_path.read_text(encoding="utf-8")
    assert "#00FF7F" not in raw.upper()
    assert tokens.ACCENT == "#36E4FF"
    assert tokens.BG == "#151517"
    assert min(tokens.TITLE_PX, tokens.HEADING_PX, tokens.BODY_PX, tokens.LABEL_PX, tokens.CAPTION_PX) >= 13


def test_design_contrast_ratios_meet_wcag_aa():
    assert _contrast_ratio(tokens.TEXT, tokens.BG) >= 4.5
    assert _contrast_ratio(tokens.TEXT_MUTED, tokens.BG) >= 4.5
    assert _contrast_ratio(tokens.ACCENT, tokens.BG) >= 4.5
    assert _contrast_ratio(tokens.ON_ACCENT, tokens.ACCENT) >= 10.0
    assert _contrast_ratio(tokens.OK, tokens.BG) >= 4.5
    assert _contrast_ratio(tokens.WARN, tokens.BG) >= 4.5
    assert _contrast_ratio(tokens.STOP, tokens.BG) >= 4.5


def test_no_raw_hex_colors_or_small_fonts_outside_tokens():
    ui_root = Path(__file__).resolve().parent.parent / "src" / "ui"
    hex_re = re.compile(r"#[0-9A-Fa-f]{6}\b")
    font_px_re = re.compile(r"font(?:-size)?\s*:[^;\"']*?\b(\d{1,2})px")
    offenders: list[str] = []

    for sub in ("atoms", "molecules", "organisms", "templates"):
        folder = ui_root / sub
        if not folder.exists():
            continue
        for py in folder.glob("*.py"):
            text = py.read_text(encoding="utf-8")
            if hex_re.search(text):
                offenders.append(f"{py.name}: raw hex color")
            for match in font_px_re.finditer(text):
                if int(match.group(1)) < 13:
                    offenders.append(f"{py.name}: font size {match.group(1)}px < 13px")

    assert offenders == []
