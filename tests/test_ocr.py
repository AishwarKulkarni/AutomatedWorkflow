from __future__ import annotations

from core.router import RequestRouter
from drivers.ocr import OcrWord, WinRtOcr, match_unique_ocr_label
from tests.fakes import FakeDriver


def test_ocr_matches_only_unique_label_and_stays_point_only():
    words = [
        OcrWord("Settings", 10, 20, 80, 24),
        OcrWord("OK", 100, 100, 30, 20),
        OcrWord("OK", 200, 100, 30, 20),
    ]
    hit = match_unique_ocr_label(words, "settings")
    assert hit is not None
    assert hit.control_id == ""  # OCR is strictly point/label-only
    assert hit.role == "ocr_label"
    assert match_unique_ocr_label(words, "ok") is None  # ambiguous -> None

    ocr = WinRtOcr(backend=lambda: words)
    router = RequestRouter(ocr_finder=ocr.find_label)
    driver = FakeDriver(controls=[])  # No UIA match -> falls back to OCR
    res = router.route("point to Settings", driver=driver)
    assert res.route == "point"
    assert res.ocr_label == "Settings"
    assert res.used_ai is False
