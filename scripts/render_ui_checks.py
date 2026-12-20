"""Render Notch's own offscreen UI for layout review, using temporary state."""
import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"
import sys
from pathlib import Path
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from PyQt6.QtWidgets import QApplication
from core.config import ConfigStore
from ui.ui import Notch
from core.secrets import SecretVault, InMemorySecretBackend

app = QApplication([])
folder = Path(".runtime-validation") / ("ui-" + os.environ.get("QT_SCALE_FACTOR", "1"))
folder.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory() as data:
    notch = Notch(config_store=ConfigStore(Path(data)), secret_vault=SecretVault(InMemorySecretBackend()))
    notch.set_reduced_motion(True)
    notch.show()
    notch.expand()
    for view in ("chat", "workflows", "settings", "setup"):
        notch.switch_view(view)
        if view == "setup":
            notch.setup_page.set_step("ai")
        app.processEvents()
        notch.grab().save(str(folder / (view + ".png")))
    for step in ("practice", "ready"):
        notch.setup_page.set_step(step)
        app.processEvents()
        notch.grab().save(str(folder / ("setup-" + step + ".png")))
    notch.collapse(animated=False)
    notch.set_agent_state("think")
    notch.set_task_active(True)
    app.processEvents()
    notch.grab().save(str(folder / "collapsed.png"))
    notch.close()
print(folder)
