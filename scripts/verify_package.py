"""Reject user data, reference code and unexpected links in release folders."""
from pathlib import Path
import sys


def verify(root):
    if not (root / "Notch.exe").is_file() or not (root / "NotchCLI.exe").is_file():
        raise ValueError("Both desktop and terminal launchers are required.")
    forbidden = {"preferences.json", "chats.json", "workflows.json", "auth.json", ".env", ".git",
                 "Opensky", "node_modules", "conversations", "tests"}
    for path in root.rglob("*"):
        if path.is_symlink() or path.name in forbidden or path.suffix.lower() in (".pem", ".key"):
            raise ValueError("Release contains unexpected content.")
    return True


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve())
    print("Package contents verified.")
