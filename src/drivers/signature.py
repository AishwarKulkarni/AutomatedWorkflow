"""Authenticode verification with a fixed script and environment-bound file path."""
import os
from pathlib import Path
import re
import subprocess

from core.secrets import scrubbed_child_env


def verify_signature(path, thumbprint):
    if not re.fullmatch(r"[a-fA-F0-9]{40,64}", thumbprint):
        raise OSError("The release signing identity is not configured.")
    import base64
    script = (
        "$s = Get-AuthenticodeSignature -LiteralPath $env:NOTCH_VERIFY_FILE; "
        "if ($s.Status -ne 'Valid' -or $s.SignerCertificate.Thumbprint -ne $env:NOTCH_VERIFY_CERT) { exit 1 }; exit 0"
    )
    env = scrubbed_child_env()
    env["NOTCH_VERIFY_FILE"] = str(Path(path).resolve())
    env["NOTCH_VERIFY_CERT"] = thumbprint
    powershell = Path(os.environ.get("WINDIR", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    result = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-EncodedCommand",
                             base64.b64encode(script.encode("utf-16le")).decode("ascii")],
                            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            timeout=20, shell=False,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise OSError("Installer signature does not match the Notch publisher.")
