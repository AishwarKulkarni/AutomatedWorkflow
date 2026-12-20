"""Known native font files used when Qt's offscreen font database is empty."""
import os
from pathlib import Path
import sys


def fallback_font_files():
    if sys.platform != "win32":
        return []
    root = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    return [root / name for name in ("segoeui.ttf", "segoeuib.ttf", "seguisym.ttf",
                                     "consola.ttf", "malgun.ttf", "msyh.ttc", "msjh.ttc")
            if (root / name).is_file()]
