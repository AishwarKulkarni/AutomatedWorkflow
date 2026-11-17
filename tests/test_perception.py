"""Unit tests for Screen Perception (Screenshot Capture and OCR Vision)."""

from __future__ import annotations

import base64
import io
import json
from unittest.mock import MagicMock, patch
import pytest
from PIL import Image

from src.automation.perception import (
    DesktopPerception,
    capture_screen,
    read_screen_ocr,
)


class DummyActionController:
    """Mock ActionController for testing OCR delegator."""

    def __init__(self, ocr_output: str = "Sample Screen Text", success: bool = True):
        self.ocr_output = ocr_output
        self.success = success
        self.last_action = None
        self.last_args = None
        self.last_target_app = None

    def execute_action(self, action_name: str, args=None, target_app=None):
        self.last_action = action_name
        self.last_args = args
        self.last_target_app = target_app
        if action_name == "ReadWindowText":
            return {
                "success": self.success,
                "output": self.ocr_output if self.success else "",
                "error": "" if self.success else "OCR failed",
                "duration_ms": 10,
            }
        return {"success": False, "output": "", "error": f"Unknown {action_name}"}


def test_normalize_region():
    p = DesktopPerception()
    assert p._normalize_region(None) is None
    assert p._normalize_region("chat_panel") == "right:35%"
    assert p._normalize_region("right:25%") == "right:25%"


def test_parse_region_crop():
    p = DesktopPerception()
    width, height = 1000, 800

    # Right 30%
    crop = p._parse_region_crop("right:30%", width, height)
    assert crop == (700, 0, 1000, 800)

    # Left 20%
    crop = p._parse_region_crop("left:20%", width, height)
    assert crop == (0, 0, 200, 800)

    # Top 25%
    crop = p._parse_region_crop("top:25%", width, height)
    assert crop == (0, 0, 1000, 200)

    # Bottom 50%
    crop = p._parse_region_crop("bottom:50%", width, height)
    assert crop == (0, 400, 1000, 800)

    # Explicit rect [100, 150, 300, 200] -> left 100, top 150, right 400, bottom 350
    crop = p._parse_region_crop("[100, 150, 300, 200]", width, height)
    assert crop == (100, 150, 400, 350)


def test_capture_screen_mocked_image():
    mock_img = Image.new("RGB", (1920, 1080), color=(100, 150, 200))

    with patch("PIL.ImageGrab.grab", return_value=mock_img):
        res = capture_screen(target_app="App_Notepad", region="right:35%", max_dim=800)

    assert res["success"] is True
    assert res["format"] == "jpeg"
    assert "image_b64" in res
    assert res["width"] <= 800
    assert res["height"] <= 800

    # Validate base64 payload decodes into a valid image
    img_data = base64.b64decode(res["image_b64"])
    decoded = Image.open(io.BytesIO(img_data))
    assert decoded.format == "JPEG"


def test_read_screen_ocr_delegation():
    ctrl = DummyActionController(ocr_output="Detected File Edit View in Notepad", success=True)
    res = read_screen_ocr(target_app="App_Notepad", region="top:25%", action_controller=ctrl)

    assert res["success"] is True
    assert res["text"] == "Detected File Edit View in Notepad"
    assert ctrl.last_action == "ReadWindowText"
    assert ctrl.last_target_app == "App_Notepad"
    assert ctrl.last_args == ["top:25%"]


def test_read_screen_ocr_failure():
    ctrl = DummyActionController(success=False)
    res = read_screen_ocr(target_app="App_Notepad", action_controller=ctrl)

    assert res["success"] is False
    assert res["error"] == "OCR failed"
