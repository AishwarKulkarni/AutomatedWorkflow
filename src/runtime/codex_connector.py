"""Optional pinned @openai/codex connector download specification (SHA-512 verified)."""

from __future__ import annotations

from pathlib import Path

from runtime.downloader import DownloadSpec, download_verified

PINNED_CODEX_VERSION = "0.178.0"


def build_codex_download_spec(url: str, sha512: str, expected_size: int, dest_dir: Path) -> DownloadSpec:
    return DownloadSpec(
        url=url,
        dest=Path(dest_dir) / f"codex-{PINNED_CODEX_VERSION}.tgz",
        sha512=sha512,
        expected_size=expected_size,
    )


def download_codex_connector(url: str, sha512: str, expected_size: int, dest_dir: Path, **kwargs) -> Path:
    spec = build_codex_download_spec(url, sha512, expected_size, dest_dir)
    return download_verified(spec, **kwargs)
