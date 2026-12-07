"""
ahk_bridge.py — Persistent AHK subprocess manager.

Responsibilities:
  - Spawns `agent_runner.ahk` as a subprocess with piped stdin/stdout/stderr.
  - Exposes a synchronous `call(action_name, args, target_app)` method that
    writes a JSON command and blocks (up to a bounded timeout) for a JSON result line.
  - Watches for unexpected process death and restarts automatically.
  - Captures AHK stderr and logs it for debugging.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import subprocess
import threading
import time
from typing import Any

from automation.app_locator import AUTOHOTKEY_TARGET, AppLocator
from config import AHK_RUNNER_PATH, PROJECT_ROOT, action_result

logger = logging.getLogger(__name__)


class AHKBridge:
    """Manages a persistent AHK subprocess and provides a synchronous call interface."""

    _RUNNER_PATH = AHK_RUNNER_PATH
    _RESTART_DELAY_S = 1.0
    _DEFAULT_CALL_TIMEOUT_S = 15.0

    def __init__(self, locator: AppLocator | None = None) -> None:
        self._locator = locator if locator is not None else AppLocator()
        self._proc: subprocess.Popen | None = None
        self._stdout_queue: queue.Queue[bytes | None] = queue.Queue()
        self._io_lock = threading.Lock()
        self._proc_lock = threading.Lock()
        self._stderr_thread: threading.Thread | None = None
        self._stdout_thread: threading.Thread | None = None
        self._watcher_thread: threading.Thread | None = None
        self._running = False

    # ── Public API ────────────────────────────────────────────────────────────

    def start(self) -> None:
        """Spawn the AHK subprocess. Called once on application startup."""
        with self._proc_lock:
            self._running = True
            self._spawn_locked()
        self._start_watcher()

    def stop(self) -> None:
        """Terminate the AHK process on application shutdown."""
        with self._proc_lock:
            self._running = False
            self._kill_proc_locked()

    def call(
        self,
        action_name: str,
        args: list[str] | None = None,
        target_app: str | None = None,
        target_exec: str | None = None,
        target_win: str | None = None,
    ) -> dict[str, Any]:
        """
        Send a single action to AHK and return the structured result.

        Returns a dict with keys: success (bool), output (str), error (str),
        duration_ms (int). Never raises; failures are encoded in the result.
        """
        args_list = list(args) if args is not None else []
        command: dict[str, Any] = {"action": action_name, "args": args_list}
        if target_app:
            command["target_app"] = target_app
        if target_exec:
            command["target_exec"] = target_exec
        if target_win:
            command["target_win"] = target_win

        timeout_s = self._resolve_timeout(action_name, args_list)

        with self._io_lock:
            with self._proc_lock:
                proc = self._proc
                out_queue = self._stdout_queue

            if proc is None or proc.poll() is not None or proc.stdin is None:
                return action_result(False, error="AHK process is not running")

            t_start = time.monotonic()
            try:
                line = json.dumps(command) + "\n"
                proc.stdin.write(line.encode("utf-8"))
                proc.stdin.flush()
            except OSError as exc:
                return action_result(False, error=f"Failed to write command to AHK: {exc}")

            try:
                raw = out_queue.get(timeout=timeout_s)
            except queue.Empty:
                duration_ms = int((time.monotonic() - t_start) * 1000)
                with self._proc_lock:
                    if self._proc is proc:
                        self._kill_proc_locked()
                return action_result(
                    False,
                    error=f"AHK action '{action_name}' timed out after {timeout_s:.0f}s",
                    duration_ms=duration_ms,
                )

            duration_ms = int((time.monotonic() - t_start) * 1000)
            if not raw:
                return action_result(
                    False,
                    error="AHK process closed stdout unexpectedly",
                    duration_ms=duration_ms,
                )

            try:
                result = json.loads(raw.decode("utf-8").strip())
                if not isinstance(result, dict):
                    return action_result(False, error="Invalid non-object JSON from AHK", duration_ms=duration_ms)
                if "duration_ms" not in result:
                    result["duration_ms"] = duration_ms
                return result
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                return action_result(False, error=f"Invalid JSON from AHK: {exc}", duration_ms=duration_ms)

    # ── Internal ──────────────────────────────────────────────────────────────

    def _resolve_timeout(self, action_name: str, args: list[str]) -> float:
        if action_name == "WaitForText":
            try:
                wait_sec = float(args[1]) if len(args) >= 2 else 60.0
            except (TypeError, ValueError):
                wait_sec = 60.0
            return max(self._DEFAULT_CALL_TIMEOUT_S, wait_sec + 5.0)
        return self._DEFAULT_CALL_TIMEOUT_S

    def _resolve_ahk_exe(self) -> str:
        """Resolve the AutoHotkey executable path via AHK_PATH env or AppLocator."""
        ahk_env = os.getenv("AHK_PATH")
        if ahk_env and os.path.isfile(ahk_env):
            return ahk_env

        located = self._locator.locate_target(AUTOHOTKEY_TARGET)
        if located:
            return located

        return ahk_env or "AutoHotkey.exe"

    def _spawn(self) -> None:
        with self._proc_lock:
            self._spawn_locked()

    def _spawn_locked(self) -> None:
        """Launch the AHK subprocess. Caller must hold _proc_lock."""
        ahk_exe = self._resolve_ahk_exe()
        runner_path = self._RUNNER_PATH
        try:
            proc = subprocess.Popen(
                [ahk_exe, "/ErrorStdOut=UTF-8", runner_path],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=str(PROJECT_ROOT),
            )
            out_queue: queue.Queue[bytes | None] = queue.Queue()
            self._proc = proc
            self._stdout_queue = out_queue
            logger.info("AHKBridge: spawned PID %d", proc.pid)

            self._stdout_thread = threading.Thread(
                target=self._drain_stdout, args=(proc, out_queue), daemon=True
            )
            self._stdout_thread.start()

            self._stderr_thread = threading.Thread(
                target=self._drain_stderr, args=(proc,), daemon=True
            )
            self._stderr_thread.start()
        except OSError as exc:
            logger.error(
                "AHKBridge: could not launch AHK executable '%s' (%s). Set AHK_PATH in .env if needed.",
                ahk_exe,
                exc,
            )
            self._proc = None

    def _kill_proc(self) -> None:
        with self._proc_lock:
            self._kill_proc_locked()

    def _kill_proc_locked(self) -> None:
        """Terminate the AHK process if it is alive. Caller must hold _proc_lock."""
        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            self._stdout_queue.put(None)

    @staticmethod
    def _drain_stdout(proc: subprocess.Popen, out_queue: queue.Queue[bytes | None]) -> None:
        """Read stdout lines for one process instance and push them into its queue."""
        try:
            if proc.stdout is not None:
                for raw in proc.stdout:
                    out_queue.put(raw)
        except Exception:
            pass
        finally:
            out_queue.put(None)

    @staticmethod
    def _drain_stderr(proc: subprocess.Popen) -> None:
        """Read AHK stderr and log each line. Runs in a daemon thread."""
        try:
            if proc.stderr is not None:
                for raw in proc.stderr:
                    line = raw.decode("utf-8", errors="replace").rstrip()
                    if line:
                        logger.warning("AHK stderr: %s", line)
        except Exception:
            pass

    def _start_watcher(self) -> None:
        """Start a background thread that watches for unexpected process death."""
        if self._watcher_thread is not None and self._watcher_thread.is_alive():
            return
        self._watcher_thread = threading.Thread(
            target=self._watch_loop, daemon=True
        )
        self._watcher_thread.start()

    def _watch_loop(self) -> None:
        """Poll the process and restart it if it exits unexpectedly."""
        while True:
            time.sleep(0.5)
            with self._proc_lock:
                if not self._running:
                    break
                proc = self._proc
                exited = proc is not None and proc.poll() is not None
                returncode = proc.returncode if exited and proc is not None else None

            if exited:
                logger.warning(
                    "AHKBridge: process exited unexpectedly (code %s). Restarting in %.1fs…",
                    returncode,
                    self._RESTART_DELAY_S,
                )
                time.sleep(self._RESTART_DELAY_S)
                with self._proc_lock:
                    if not self._running:
                        break
                    if self._proc is proc:
                        self._spawn_locked()
