from __future__ import annotations

import os

from runtime.whisper_server import ILLEGAL_INSTRUCTION_EXIT, WhisperServer


class _FakeProc:
    def __init__(self, rc=None):
        self._rc = rc
        self.stdin = None
        self.terminated = False

    def poll(self):
        return self._rc

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        return self._rc or 0

    def kill(self):
        self.terminated = True


def test_whisper_server_uses_loopback_secret_prefix_and_scrubs_env(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-must-not-leak")
    (tmp_path / "whisper-server.exe").write_bytes(b"exe")
    (tmp_path / "ggml-base-q5_1.bin").write_bytes(b"model")

    seen_args: list[list[str]] = []
    seen_envs: list[dict[str, str]] = []

    def spawner(args, **kwargs):
        seen_args.append(args)
        seen_envs.append(kwargs["env"])
        return _FakeProc(rc=None)

    server = WhisperServer(tmp_path, spawner=spawner, warm_fn=lambda url: "/inference" in url)
    assert server.start() is True
    try:
        assert server.base_url().startswith("http://127.0.0.1:")
        assert len(server.secret_prefix) == 32
        assert "127.0.0.1" in seen_args[0]
        assert "OPENAI_API_KEY" not in seen_envs[0]
        assert "OPENAI_API_KEY" in os.environ  # Only child env was scrubbed here
    finally:
        server.stop()


def test_whisper_server_falls_back_to_compat_on_illegal_instruction(tmp_path):
    (tmp_path / "whisper-server.exe").write_bytes(b"exe")
    (tmp_path / "whisper-server-compat.exe").write_bytes(b"compat")
    (tmp_path / "ggml-base-q5_1.bin").write_bytes(b"model")

    calls: list[str] = []

    def spawner(args, **kwargs):
        calls.append(args[0])
        if "compat" not in args[0]:
            return _FakeProc(rc=ILLEGAL_INSTRUCTION_EXIT)
        return _FakeProc(rc=None)

    server = WhisperServer(tmp_path, spawner=spawner, warm_fn=lambda _url: True)
    assert server.start() is True
    try:
        assert server.use_compat is True
        assert any("whisper-server-compat.exe" in c for c in calls)
    finally:
        server.stop()
