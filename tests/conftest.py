import os
import sys
import pytest

# Ensure offscreen Qt platform for headless test execution
os.environ["QT_QPA_PLATFORM"] = "offscreen"

# Preload onnxruntime before PyQt6 initializes QApplication on Windows to avoid
# a native DLL initialization access violation when voice tests import faster_whisper/VAD.
try:
    import onnxruntime  # noqa: F401
except Exception:
    pass

@pytest.fixture(scope="session")
def qapp():
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app
