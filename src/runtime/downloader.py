"""Resumable HTTPS-only downloader with .part files, headroom check, and digest verification."""

from __future__ import annotations

import hashlib
import os
import shutil
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

HEADROOM_BYTES = 200 * 1024 * 1024  # 200 MB free space headroom
DEFAULT_STALL_TIMEOUT_S = 30.0
CHUNK_SIZE = 64 * 1024


class DownloadError(RuntimeError):
    """Raised when a verified download cannot complete safely."""


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlparse(newurl)
        if parsed.scheme != "https":
            raise DownloadError(f"Refusing non-HTTPS redirect to {parsed.scheme!r}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


@dataclass(frozen=True)
class DownloadSpec:
    url: str
    dest: Path
    sha256: str = ""
    sha512: str = ""
    expected_size: int = 0


def verify_file_digest(path: Path, *, sha256: str = "", sha512: str = "") -> bool:
    """Stream-verify file SHA-256 and/or SHA-512 hex digest."""
    if not path.is_file():
        return False
    if sha256:
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(CHUNK_SIZE), b""):
                h.update(chunk)
        if h.hexdigest().lower() != sha256.lower():
            return False
    if sha512:
        h512 = hashlib.sha512()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(CHUNK_SIZE), b""):
                h512.update(chunk)
        if h512.hexdigest().lower() != sha512.lower():
            return False
    return True


def _check_disk_headroom(dest_dir: Path, required_bytes: int, headroom: int = HEADROOM_BYTES) -> None:
    dest_dir.mkdir(parents=True, exist_ok=True)
    usage = shutil.disk_usage(dest_dir)
    if usage.free < (required_bytes + headroom):
        raise DownloadError("Not enough free disk space for this download.")


def download_verified(
    spec: DownloadSpec,
    *,
    on_progress: Callable[[int, int], None] | None = None,
    opener: Callable[..., object] | None = None,
    headroom_bytes: int = HEADROOM_BYTES,
    timeout_s: float = DEFAULT_STALL_TIMEOUT_S,
    is_cancelled: Callable[[], bool] = lambda: False,
) -> Path:
    """Download HTTPS URL to .part with Range resume, verify digest, then atomically rename."""
    if is_cancelled():
        raise DownloadError("Download cancelled.")
    parsed = urllib.parse.urlparse(spec.url)
    if parsed.scheme != "https":
        raise DownloadError("Downloads must use HTTPS.")
    if not spec.sha256 and not spec.sha512:
        raise DownloadError("Download requires a pinned SHA-256 or SHA-512 digest.")

    if spec.dest.is_file() and verify_file_digest(spec.dest, sha256=spec.sha256, sha512=spec.sha512):
        return spec.dest

    _check_disk_headroom(spec.dest.parent, max(0, spec.expected_size), headroom=headroom_bytes)
    part_path = spec.dest.with_suffix(spec.dest.suffix + ".part")
    resume_from = part_path.stat().st_size if part_path.is_file() else 0

    headers = {}
    if resume_from > 0:
        headers["Range"] = f"bytes={resume_from}-"

    req = urllib.request.Request(spec.url, headers=headers)
    if opener is None:
        http_opener = urllib.request.build_opener(_NoRedirectHandler())
        open_fn = http_opener.open
    else:
        open_fn = opener

    try:
        resp = open_fn(req, timeout=timeout_s)
    except Exception as exc:
        raise DownloadError("Download failed. Check your connection and retry.") from exc

    status = getattr(resp, "status", 200)
    if status == 200 and resume_from > 0:
        # Server ignored Range header; restart from 0 cleanly.
        resume_from = 0
        mode = "wb"
    elif status == 206 and resume_from > 0 and not str(getattr(resp, "headers", {}).get("Content-Range", "")).startswith(f"bytes {resume_from}-"):
        resp.close()
        raise DownloadError("Invalid download resume response.")
    elif status in (200, 206):
        mode = "ab" if resume_from > 0 else "wb"
    else:
        raise DownloadError(f"Download returned HTTP {status}.")

    total = spec.expected_size
    if not total:
        cl = getattr(resp, "headers", {}).get("Content-Length") if hasattr(resp, "headers") else None
        if cl and str(cl).isdigit():
            total = int(cl) + resume_from

    written = resume_from
    try:
        with resp, part_path.open(mode) as out:
            while True:
                if is_cancelled():
                    raise DownloadError("Download cancelled.")
                chunk = resp.read(CHUNK_SIZE)
                if not chunk:
                    break
                out.write(chunk)
                written += len(chunk)
                if on_progress is not None:
                    on_progress(written, total)
            out.flush()
            os.fsync(out.fileno())
    except Exception as exc:
        raise DownloadError("Download cancelled." if is_cancelled() else "Download interrupted. Retry to resume.") from exc

    if not verify_file_digest(part_path, sha256=spec.sha256, sha512=spec.sha512):
        try:
            part_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise DownloadError("Downloaded file did not match its pinned checksum and was deleted.")

    if is_cancelled():
        raise DownloadError("Download cancelled.")
    if spec.expected_size and written != spec.expected_size:
        part_path.unlink(missing_ok=True)
        raise DownloadError("Downloaded file has an unexpected size.")
    os.replace(part_path, spec.dest)
    return spec.dest
