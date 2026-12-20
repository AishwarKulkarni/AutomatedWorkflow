"""Read-only release discovery and verified update downloads for the fixed Notch repository."""
import json
from pathlib import Path
import re
import urllib.request

from runtime.downloader import DownloadError, DownloadSpec, download_verified

VERSION = "1.0.0"
REPOSITORY = "AishwarKulkarni/AutomatedWorkflow"
RELEASE_API = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
# Set to the release certificate thumbprint when signing is configured.
PUBLISHER_THUMBPRINT = ""


def version_tuple(value):
    if not isinstance(value, str) or not re.fullmatch(r"v?\d+\.\d+\.\d+", value):
        raise ValueError("Expected a stable release version.")
    return tuple(int(part) for part in value.removeprefix("v").split("."))


def check_release(opener=urllib.request.urlopen):
    request = urllib.request.Request(RELEASE_API, headers={"Accept": "application/vnd.github+json",
                                                          "User-Agent": "Notch"})
    with opener(request, timeout=10) as response:
        data = response.read(262145)
    if len(data) > 262144:
        raise DownloadError("Update manifest exceeded its size limit.")
    release = json.loads(data)
    if release.get("draft") or release.get("prerelease"):
        return None
    tag = release.get("tag_name")
    if version_tuple(tag) <= version_tuple(VERSION):
        return None
    for asset in release.get("assets", []):
        if asset.get("name") != "Notch-Setup.exe":
            continue
        url, digest = asset.get("browser_download_url", ""), asset.get("digest", "")
        expected = f"https://github.com/{REPOSITORY}/releases/download/{tag}/Notch-Setup.exe"
        if url != expected or not re.fullmatch(r"sha256:[a-fA-F0-9]{64}", digest):
            raise DownloadError("The release does not contain a verified installer.")
        size = asset.get("size")
        if not isinstance(size, int) or not 0 < size <= 500_000_000:
            raise DownloadError("Unexpected installer size.")
        return {"version": tag, "url": url, "sha256": digest[7:], "size": size}
    return None


def download_update(release, directory, progress, cancelled):
    # Release metadata is fetched only from the fixed GitHub repository over HTTPS.
    target = Path(directory) / "Notch-Setup.exe"
    downloaded = download_verified(DownloadSpec(release["url"], target, sha256=release["sha256"],
                                                expected_size=release["size"]),
                                   on_progress=progress, is_cancelled=cancelled)
    if PUBLISHER_THUMBPRINT:
        from drivers.signature import verify_signature
        verify_signature(downloaded, PUBLISHER_THUMBPRINT)
    return downloaded
