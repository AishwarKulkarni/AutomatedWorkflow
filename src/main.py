import logging
import os
import sys
from dotenv import load_dotenv
# Must load before PyQt6 to avoid a Windows DLL access violation when
# faster_whisper later imports onnxruntime.
try:
    import onnxruntime  # noqa: F401
except ImportError:
    pass
from PyQt6.QtWidgets import QApplication
from ui.ui import Notch

def _configure_logging() -> None:
    raw_level = os.getenv("NOTCH_LOG_LEVEL", "DEBUG").strip().upper()
    if raw_level in ("OFF", "NONE", "0", "FALSE"):
        level = logging.CRITICAL + 1
    else:
        level = getattr(logging, raw_level, logging.DEBUG)

    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        force=True,
    )

    # Keep third-party libraries quiet unless root level is already stricter.
    noisy_level = max(level, logging.WARNING)
    for lib_name in (
        "urllib3",
        "httpcore",
        "httpx",
        "faster_whisper",
        "ctranslate2",
        "huggingface_hub",
        "asyncio",
        "websockets",
        "PIL",
        "numba",
        "PyQt6",
    ):
        logging.getLogger(lib_name).setLevel(noisy_level)

    if os.getenv("NOTCH_TIMING") == "1":
        timing_logger = logging.getLogger("notch.timing")
        if timing_logger.getEffectiveLevel() > logging.INFO:
            timing_logger.setLevel(logging.INFO)


def main():
    load_dotenv()
    _configure_logging()
    logging.getLogger(__name__).info("Starting Notch Desktop Automation Assistant")

    app = QApplication(sys.argv)
    notch = Notch()
    notch.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
