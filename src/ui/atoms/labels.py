"""Atoms: Reusable text labels for Notch."""

from __future__ import annotations

from PyQt6.QtWidgets import QLabel, QWidget

from ui.tokens import (
    BRAND_NAME,
    build_body_label_style,
    build_brand_label_style,
    build_caption_label_style,
    build_heading_label_style,
    build_title_label_style,
)


from ui.tokens import translate_interface

class TranslatedLabel(QLabel):
    def __init__(self, text="", parent=None):
        super().__init__(translate_interface(text), parent)

    def setText(self, text):
        super().setText(translate_interface(text))


class BrandLabel(TranslatedLabel):
    """Notch title label shown in expanded mode."""

    def __init__(self, text: str = BRAND_NAME, parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setStyleSheet(build_brand_label_style())


class HeadingLabel(TranslatedLabel):
    """Section or sheet heading label."""

    def __init__(self, text: str = "", parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setStyleSheet(build_heading_label_style())
        self.setWordWrap(True)


class TitleLabel(TranslatedLabel):
    """Panel / setup title label."""

    def __init__(self, text: str = "", parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setStyleSheet(build_title_label_style())
        self.setWordWrap(True)


class BodyLabel(TranslatedLabel):
    """Standard body copy label (>= 14 px)."""

    def __init__(self, text: str = "", *, muted: bool = False, parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setStyleSheet(build_body_label_style(muted=muted))
        self.setWordWrap(True)


class CaptionLabel(TranslatedLabel):
    """Smallest allowed supporting label (13 px)."""

    def __init__(self, text: str = "", *, color: str | None = None, parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setStyleSheet(build_caption_label_style(color=color))
        self.setWordWrap(True)

