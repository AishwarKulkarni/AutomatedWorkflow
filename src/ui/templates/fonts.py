"""Initialize a usable font database for native and offscreen window shells."""
from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtWidgets import QApplication

from drivers.fonts import fallback_font_files
from ui.tokens import BODY_PX


def ensure_fonts():
    if QFontDatabase.families():
        return
    for path in fallback_font_files():
        QFontDatabase.addApplicationFont(str(path))
    if "Segoe UI" in QFontDatabase.families():
        font = QFont("Segoe UI")
        font.setPixelSize(BODY_PX)
        QApplication.setFont(font)
