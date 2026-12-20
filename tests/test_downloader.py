from __future__ import annotations

import hashlib
import io

import pytest

from runtime.downloader import DownloadError, DownloadSpec, download_verified


class _FakeResp:
    def __init__(self, data: bytes, status: int = 200):
        self._buf = io.BytesIO(data)
        self.status = status
        self.headers = {"Content-Length": str(len(data))}

    def read(self, size: int = -1) -> bytes:
        return self._buf.read(size)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def test_downloader_verifies_sha256_and_renames_atomically(tmp_path):
    payload = b"verified-whisper-model-bytes"
    digest = hashlib.sha256(payload).hexdigest()
    dest = tmp_path / "model.bin"
    spec = DownloadSpec(url="https://example.com/model.bin", dest=dest, sha256=digest, expected_size=len(payload))

    out = download_verified(spec, opener=lambda _req, timeout: _FakeResp(payload), headroom_bytes=0)
    assert out == dest
    assert dest.read_bytes() == payload
    assert not dest.with_suffix(".bin.part").exists()


def test_downloader_deletes_part_on_bad_digest_and_blocks_http(tmp_path):
    dest = tmp_path / "model.bin"
    spec_http = DownloadSpec(url="http://example.com/model.bin", dest=dest, sha256="a" * 64)
    with pytest.raises(DownloadError, match="HTTPS"):
        download_verified(spec_http, headroom_bytes=0)

    bad_spec = DownloadSpec(url="https://example.com/model.bin", dest=dest, sha256="0" * 64, expected_size=10)
    with pytest.raises(DownloadError, match="checksum"):
        download_verified(bad_spec, opener=lambda _req, timeout: _FakeResp(b"tampered!"), headroom_bytes=0)
    assert not dest.exists()
    assert not dest.with_suffix(".bin.part").exists()
