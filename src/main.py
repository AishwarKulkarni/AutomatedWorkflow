"""Notch application entrypoint with single-instance lock, secret vault, and live agent."""

from __future__ import annotations

import sys

from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import QApplication

from core.agent import NotchAgent
from core.diagnostics import configure_debug_logging, event
from core.config import ConfigStore
from core.secrets import SecretVault, take_provider_env
from drivers.uia_worker import UiaWorkerClient
from drivers.windows import WindowsDriver
from ui.ui import Notch

_INSTANCE_NAME = "notch-desktop-agent-single-instance"


def _acquire_single_instance(name: str = _INSTANCE_NAME) -> QLocalServer | None:
    socket = QLocalSocket()
    socket.connectToServer(name)
    if socket.waitForConnected(150):
        socket.disconnectFromServer()
        return None
    QLocalServer.removeServer(name)
    server = QLocalServer()
    if not server.listen(name):
        return None
    return server


def main() -> None:
    take_provider_env()
    configure_debug_logging(ConfigStore().data_dir, console=True)
    event("app", "startup")
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    server = _acquire_single_instance()
    if server is None:
        event("app", "already_running")
        sys.exit(0)

    vault = SecretVault()
    uia_client = UiaWorkerClient()
    driver = WindowsDriver(uia_client=uia_client)
    notch = Notch(secret_vault=vault, enable_global_hotkeys=True, enable_tray=True)
    agent = NotchAgent(notch, driver, vault=vault)

    if not notch.preferences.get("onboarded"):
        notch.switch_view("setup")
    notch.show()
    if "--startup" not in sys.argv and notch.preferences.get("onboarded") and notch.preferences.get("auto_listen"):
        from PyQt6.QtCore import QTimer
        QTimer.singleShot(0, agent.request_voice_start)
    exit_code = app.exec()
    event("app", "shutdown", exit_code=exit_code)

    agent.shutdown()
    uia_client.stop()
    server.close()
    sys.exit(exit_code)


if __name__ == "__main__":
    if "--uia-worker" in sys.argv:
        from drivers.uia_worker import _worker_main
        _worker_main()
    elif "--self-check" in sys.argv:
        import os
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        app = QApplication([])
        from core.config import ConfigStore
        from core.secrets import InMemorySecretBackend
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            from pathlib import Path
            notch = Notch(config_store=ConfigStore(Path(folder)),
                          secret_vault=SecretVault(InMemorySecretBackend()))
            notch.show()
            app.processEvents()
            notch.close()
        import av
        from websockets.sync.client import connect
        sys.exit(0)
    elif "--headless" in sys.argv or sys.executable.lower().endswith("notchcli.exe"):
        from core.headless import main as headless_main
        sys.exit(headless_main(sys.argv[1:]))
    else:
        main()
