"""Exercise the packaged worker's initialization without reading controls."""
from pathlib import Path
import json
import subprocess
import sys


def check(root):
    process = subprocess.run([str(Path(root) / "NotchCLI.exe"), "--uia-worker"],
                             input=json.dumps({"cmd": "ping"}) + "\n",
                             capture_output=True, text=True, timeout=30)
    if process.returncode or json.loads(process.stdout).get("ok") is not True:
        raise RuntimeError("Packaged accessibility worker could not initialize.")
    print("Packaged accessibility worker is ready.")


if __name__ == "__main__":
    check(sys.argv[1])
