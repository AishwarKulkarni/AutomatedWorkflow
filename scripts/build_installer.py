"""Build the per-user installer using a pinned, verified Inno Setup compiler."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from runtime.downloader import DownloadSpec, download_verified


def main():
    if sys.platform != "win32":
        raise SystemExit("Windows is required to build the installer.")
    tooling = ROOT / "build" / "toolchain"
    compiler = tooling / "Inno" / "ISCC.exe"
    if not compiler.is_file():
        setup = download_verified(DownloadSpec(
            "https://github.com/jrsoftware/issrc/releases/download/is-7_1_1/innosetup-7.1.1-x64.exe",
            tooling / "inno-setup.exe",
            sha256="8a5a6711c3766a6e5fb74f280ba0e3551e719ce94538d901fdbd1f8f9920b3f0"))
        subprocess.run([str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER",
                        "/NOICONS", "/DIR=" + str(compiler.parent)], check=True, timeout=180,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    subprocess.run([str(compiler), str(ROOT / "scripts" / "installer.iss")], check=True, timeout=180)


if __name__ == "__main__":
    main()
