"""Helper lifetime regression. No desktop input, microphone or network."""
import ctypes
import ctypes.wintypes as wt
from pathlib import Path
import subprocess
import sys

import pytest

from core.secrets import scrubbed_child_env


@pytest.mark.skipif(sys.platform != "win32", reason="Windows job ownership")
def test_native_helper_dies_when_parent_exits_without_cleanup():
    program = """
import os, subprocess, sys
from drivers.processes import attach_child_job
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(3)"],
                         creationflags=subprocess.CREATE_NO_WINDOW,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
job = attach_child_job(child)
print(child.pid, flush=True)
os._exit(0)
"""
    env = scrubbed_child_env()
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    parent = subprocess.run([sys.executable, "-c", program], env=env, capture_output=True,
                            text=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
    assert parent.returncode == 0, parent.stderr
    pid = int(parent.stdout.strip())
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    kernel.OpenProcess.restype = wt.HANDLE
    kernel.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
    kernel.WaitForSingleObject.restype = wt.DWORD
    kernel.CloseHandle.argtypes = [wt.HANDLE]
    handle = kernel.OpenProcess(0x100000, False, pid)
    if handle:
        try:
            assert kernel.WaitForSingleObject(handle, 1000) == 0
        finally:
            kernel.CloseHandle(handle)
