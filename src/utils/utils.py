import logging
import sys
import threading

import keyboard
from PyQt6.QtCore import QThread, pyqtSignal

logger = logging.getLogger(__name__)


def _steal_windows_focus(hwnd):
    """On Windows, a background hotkey can't call SetForegroundWindow
    directly — it silently no-ops. Tapping Alt first resets that lock so
    the window actually takes keyboard focus instead of just flashing."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        user32 = ctypes.windll.user32
        user32.keybd_event(0x12, 0, 0, 0)      # Alt down
        user32.SetForegroundWindow(hwnd)
        user32.keybd_event(0x12, 0, 0x2, 0)    # Alt up
    except Exception:
        pass


class HotkeyThread(QThread):
    toggle = pyqtSignal()
    toggle_voice = pyqtSignal()

    def __init__(self):
        super().__init__()
        self._stop_event = threading.Event()
        self.key_pressed = False

    def stop(self):
        """Unhook global hotkeys and wake the background thread for clean shutdown."""
        logger.debug("Stopping HotkeyThread")
        self.key_pressed = False
        try:
            keyboard.unhook_all()
        except Exception:
            pass
        self._stop_event.set()

    def run(self):
        self._stop_event.clear()
        self.key_pressed = False
        logger.info("HotkeyThread listening (Ctrl+Space: toggle UI, `: toggle mic)")

        keyboard.add_hotkey("ctrl+space", self.toggle.emit)

        def on_press(_e):
            if not self.key_pressed:
                self.key_pressed = True
                self.toggle_voice.emit()

        def on_release(_e):
            self.key_pressed = False

        keyboard.on_press_key("`", on_press, suppress=True)
        keyboard.on_release_key("`", on_release, suppress=True)

        self._stop_event.wait()
