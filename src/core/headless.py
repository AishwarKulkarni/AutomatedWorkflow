"""Terminal requests with NDJSON replies and the isolated native Approval Sheet."""
import argparse
import json
import signal
import sys

from core.secrets import SecretVault, take_provider_env


def parser():
    arguments = argparse.ArgumentParser(
        description="Run one Notch task. Risky actions use Notch's native Approval Sheet.")
    arguments.add_argument("--headless", action="store_true", help=argparse.SUPPRESS)
    arguments.add_argument("--provider")
    arguments.add_argument("--model")
    arguments.add_argument("--data-dir")
    arguments.add_argument("request")
    return arguments


def main(argv=None):
    args = parser().parse_args(argv)
    take_provider_env()
    from pathlib import Path
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication
    from core.agent import NotchAgent
    from core.config import ConfigStore
    from core.diagnostics import configure_debug_logging, event
    from drivers.windows import WindowsDriver
    from drivers.uia_worker import UiaWorkerClient
    from ui.ui import Notch

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    store = ConfigStore(Path(args.data_dir) if args.data_dir else None)
    configure_debug_logging(store.data_dir)
    event("app", "headless_started")
    notch = Notch(config_store=store, secret_vault=SecretVault())
    if args.provider:
        notch.update_option("provider", args.provider)
    if args.model:
        notch.update_option("model", args.model)
    worker = UiaWorkerClient()
    agent = NotchAgent(notch, WindowsDriver(uia_client=worker))
    failed = []
    interrupted = []
    def output(text):
        print(json.dumps({"type": "reply", "text": text}, ensure_ascii=False), flush=True)
    agent._ui_reply.connect(output)
    agent._ui_final_reply.connect(lambda epoch, text: output(text))
    agent._ui_preview.connect(lambda epoch, text: print(json.dumps({"type": "preview", "text": text}), flush=True))
    agent._ui_approval_open.connect(lambda request: print(json.dumps({
        "type": "approval", "title": request.facts.title, "detail": request.facts.detail_text}), flush=True))
    agent._ui_state.connect(lambda state: failed.append(state) if state == "error" else None)
    agent.local_completed.connect(lambda command, ok, message: failed.append(message) if not ok else None)
    def finished(active):
        if not active:
            print(json.dumps({"type": "completed", "success": not failed and not interrupted}), flush=True)
            app.quit()
    agent._ui_task_active.connect(finished)
    def interrupt(*_):
        interrupted.append(True)
        agent.cancel_active_task()
        app.quit()
    previous = signal.signal(signal.SIGINT, interrupt)
    timer = QTimer()
    timer.timeout.connect(lambda: None)
    timer.start(100)
    try:
        notch.input.setText(args.request)
        notch.send()
        app.exec()
        return 130 if interrupted else (1 if failed else 0)
    finally:
        signal.signal(signal.SIGINT, previous)
        timer.stop()
        agent.shutdown()
        worker.stop()
        notch.close()
