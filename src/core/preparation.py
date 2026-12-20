"""UI runtime preparation and local microphone diagnostics."""
import array
import os
import threading
import time

from core.diagnostics import event

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from runtime.installer import RuntimeInstaller, probe_codex
from runtime.downloader import DownloadError
from runtime.whisper_server import WhisperServer
from drivers.base import same_window


class PreparationController(QObject):
    status = pyqtSignal(str, bool)
    practice_done = pyqtSignal(str, str, bool)
    update_available = pyqtSignal(bool)
    update_ready = pyqtSignal(bool)

    def __init__(self, agent, installer=None):
        super().__init__(agent)
        self.agent = agent
        self.installer = installer or RuntimeInstaller(agent.data_dir)
        self.cancelled = threading.Event()
        self.busy = False
        self.pending_practice = None
        self._practice_window = None
        self._practice_stable_since = 0.0
        self._practice_deadline = 0.0
        self._practice_started = False
        self.release = None
        self.update_file = None
        self.practice_timer = QTimer(self)
        self.practice_timer.setInterval(100)
        self.practice_timer.timeout.connect(self._start_practice)
        agent.notch.stop_requested.connect(self.cancel_practice)
        notch = agent.notch
        for controls in (notch.settings_page.runtime_controls, notch.setup_page.runtime_controls):
            controls.install_requested.connect(self.install)
            controls.cancel_requested.connect(self.cancel)
            controls.mic_test_requested.connect(self.mic_test)
            self.status.connect(controls.set_status)
        self.status.connect(lambda text, busy: notch.settings_page.show_status(text))
        notch.setup_page.practice_requested.connect(self.practice)
        notch.setup_page.practice_skipped.connect(self.skip_practice)
        self.practice_done.connect(notch.setup_page.practice_result)
        agent.local_completed.connect(self.completed)
        notch.settings_page.updates_requested.connect(self.check_updates)
        notch.settings_page.update_download_requested.connect(self.download_update)
        notch.settings_page.update_install_requested.connect(self.install_update)
        self.update_available.connect(notch.settings_page.update_download_btn.setVisible)
        self.update_ready.connect(notch.settings_page.update_install_btn.setVisible)
        self.update_timer = QTimer(self)
        self.update_timer.setInterval(6 * 60 * 60 * 1000)
        self.update_timer.timeout.connect(self.automatic_check)
        self.update_timer.start()
        QTimer.singleShot(1000, self.automatic_check)

    def cancel(self):
        event("preparation", "cancel_requested")
        self.cancelled.set()

    def _run(self, work):
        if self.busy:
            event("preparation", "busy")
            return
        event("preparation", "started")
        self.busy = True
        self.cancelled.clear()
        self.status.emit("Preparing…", True)
        def run():
            try:
                message = work()
                if self.cancelled.is_set():
                    message = "Cancelled. Choose Download or Test to retry."
                self.status.emit(message, False)
                event("preparation", "finished", cancelled=self.cancelled.is_set())
            except DownloadError as exc:
                event("preparation", "download_failed", cancelled=self.cancelled.is_set())
                self.status.emit("Cancelled." if self.cancelled.is_set() else str(exc), False)
            except Exception:
                event("preparation", "failed", cancelled=self.cancelled.is_set())
                self.status.emit("Cancelled." if self.cancelled.is_set() else
                                 "Preparation failed. Check your connection and free space, then retry.", False)
            finally:
                self.busy = False
        threading.Thread(target=run, daemon=True).start()

    def install(self, kind):
        event("preparation", "install_requested", kind=kind)
        if self.agent._voice_active or self.agent._voice_starting:
            self.status.emit("Stop voice control before installing.", False)
            return
        def work():
            def progress(done, total):
                suffix = f" / {total / 1048576:.1f} MB" if total else " MB"
                self.status.emit(f"Downloading {kind} — {done / 1048576:.1f}" + suffix, True)
            folder = self.installer.install(kind, progress, self.cancelled.is_set)
            self.status.emit("Checking readiness…", True)
            if kind == "codex":
                probe_codex(folder / "codex.exe", self.cancelled.is_set)
            else:
                self.agent.whisper_server.stop()
                server = WhisperServer(folder)
                if not server.start(is_cancelled=self.cancelled.is_set):
                    raise RuntimeError("Voice server could not start.")
                self.agent.whisper_server = server
            return "Voice control is ready." if kind == "whisper" else "ChatGPT connector is ready. Choose ChatGPT Plan and sign in."
        self._run(work)

    def automatic_check(self):
        if self.agent.notch.preferences.get("automatic_updates") and not self.agent.notch.task_active:
            self.check_updates()

    def download_update(self):
        if not self.release:
            return
        def work():
            from runtime.updates import download_update
            self.update_file = download_update(self.release, self.agent.data_dir / "updates",
                lambda done, total: self.status.emit(
                    f"Downloading update — {done / 1048576:.1f} / {total / 1048576:.1f} MB", True),
                self.cancelled.is_set)
            self.update_ready.emit(True)
            return "Update downloaded and verified. Stop current tasks before installing."
        self._run(work)

    def install_update(self):
        if self.busy or not self.update_file or not self.release or self.agent.notch.task_active:
            self.status.emit("Stop the current task before installing.", False)
            return
        from runtime.downloader import verify_file_digest
        from runtime.updates import PUBLISHER_THUMBPRINT
        from core.secrets import scrubbed_child_env
        import subprocess
        try:
            if not verify_file_digest(self.update_file, sha256=self.release["sha256"]):
                raise OSError("Installer changed.")
            if PUBLISHER_THUMBPRINT:
                from drivers.signature import verify_signature
                verify_signature(self.update_file, PUBLISHER_THUMBPRINT)
            subprocess.Popen([str(self.update_file), "/NORESTART"], shell=False, env=scrubbed_child_env(),
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception:
            self.status.emit("Could not verify or start the installer. Download it again.", False)
            return
        self.agent.notch._quit_app()

    def check_updates(self):
        def work():
            from runtime.updates import check_release
            import urllib.error
            try:
                release = check_release()
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    return "No published compatible Notch release is available."
                raise
            self.release = release
            self.update_file = None
            self.update_ready.emit(False)
            self.update_available.emit(bool(release))
            if release:
                return f"Notch {release['version']} is available. Choose Download update."
            return "Notch is up to date."
        self._run(work)

    def mic_test(self):
        if self.agent._voice_active or self.agent._voice_starting:
            self.status.emit("Stop voice control before testing the microphone.", False)
            return
        def work():
            server = self.agent.whisper_server
            if not server.base_url() and not server.start(is_cancelled=self.cancelled.is_set):
                return "Download voice control first, then test again."
            self.status.emit("Listening for five seconds. Say a short sentence.", True)
            frames = []
            mic = self.agent._mic_factory(lambda pcm: frames.append(pcm) if len(frames) < 250 else None)
            try:
                if not mic.start():
                    return "Microphone unavailable. Check Windows microphone access."
                deadline = time.monotonic() + 5
                while len(frames) < 250 and time.monotonic() < deadline and not self.cancelled.wait(0.05):
                    pass
            finally:
                mic.stop()
            if self.cancelled.is_set():
                return "Microphone test cancelled."
            pcm = b"".join(frames)
            samples = array.array("h", pcm)
            if not samples or max(abs(x) for x in samples) < 300:
                return "No speech detected. Check the input device and try again."
            self.status.emit("Transcribing locally…", True)
            text = self.agent._whisper_client_factory(server.base_url()).transcribe(
                pcm, is_cancelled=self.cancelled.is_set)
            return "Microphone and local transcription work." if text.strip() else "No words recognized. Speak clearly and retry."
        self._run(work)

    def practice(self, command):
        if command not in ("scroll down", "open downloads", "show numbers") or self.pending_practice:
            return
        self.pending_practice = command
        self._practice_window = None
        self._practice_started = False
        self._practice_deadline = time.monotonic() + 20
        self.agent.notch.collapse(animated=False)
        self.agent.notch.overlay.show_reply("Switch to a window to practice in, then release the mouse and keys. Esc cancels.")
        self.practice_timer.start()

    def _start_practice(self):
        if not self.pending_practice or self._practice_started:
            return
        now = time.monotonic()
        if now >= self._practice_deadline:
            self.cancel_practice("No target window was ready. Switch to another app and retry, or skip practice.")
            return
        window = self.agent.driver.foreground_window()
        state = self.agent.driver.poll_user_input()
        if (not window.hwnd or window.pid == os.getpid() or window.bounds.w <= 0
                or window.bounds.h <= 0 or state.key_down or state.mouse_down):
            self._practice_window = None
            return
        if self._practice_window is None or not same_window(window, self._practice_window):
            self._practice_window = window
            self._practice_stable_since = now
            return
        if now - self._practice_stable_since < 0.4:
            return
        self.practice_timer.stop()
        self._practice_started = True
        self.agent.submit_request(self.pending_practice)

    def skip_practice(self):
        if self.pending_practice and self._practice_started:
            self.agent.cancel_active_task()
        self.cancel_practice()

    def cancel_practice(self, message="Practice stopped. Try again."):
        self.practice_timer.stop()
        command, self.pending_practice = self.pending_practice, None
        if command:
            self.practice_done.emit(command, message, False)

    def completed(self, command, ok, message):
        if command == self.pending_practice:
            self.pending_practice = None
            self.practice_done.emit(command, message if message else ("Completed." if ok else "Task stopped. Try again."), ok)
