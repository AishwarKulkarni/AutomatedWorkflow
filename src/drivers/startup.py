"""Windows per-user login startup registration using a fixed executable command."""
import os
from pathlib import Path
import subprocess
import sys


def set_launch_at_login(enabled):
    if sys.platform != "win32":
        raise OSError("Launch at login is available on Windows.")
    import winreg
    if getattr(sys, "frozen", False):
        args = [sys.executable, "--startup"]
    else:
        interpreter = Path(sys.executable).with_name("pythonw.exe")
        script = Path(__file__).resolve().parents[1] / "main.py"
        if not interpreter.is_file() or not script.is_file():
            raise OSError("A verified Python installation is required for login startup.")
        args = [str(interpreter), str(script), "--startup"]
    command = subprocess.list2cmdline(args)
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,
                           r"Software\Microsoft\Windows\CurrentVersion\Run", 0,
                           winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, "Notch", 0, winreg.REG_SZ, command)
        else:
            try:
                winreg.DeleteValue(key, "Notch")
            except FileNotFoundError:
                pass
