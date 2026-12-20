from __future__ import annotations

import pytest

from core.secrets import (
    InMemorySecretBackend,
    SecretVault,
    scrub_text,
    scrubbed_child_env,
    take_provider_env,
)


def test_env_scrubbing_and_secret_redaction():
    env = {"PATH": r"C:\Windows", "OPENAI_API_KEY": "sk-test1234567890", "CUSTOM_API_KEY": "abc"}
    captured = take_provider_env(env)
    assert captured["OPENAI_API_KEY"] == "sk-test1234567890"
    assert "OPENAI_API_KEY" not in env
    assert "CUSTOM_API_KEY" not in env
    assert env["PATH"] == r"C:\Windows"

    child = scrubbed_child_env({"HOME": "C:\\Users\\x", "GEMINI_API_KEY": "AIzaSyFakeKey1234567890"})
    assert "GEMINI_API_KEY" not in child

    scrubbed = scrub_text("Authorization: Bearer sk-abc123456789 wss://api.example.com/ws?key=secret")
    assert "sk-abc123456789" not in scrubbed
    assert "key=secret" not in scrubbed


def test_vault_binds_custom_gateway_key_to_url():
    vault = SecretVault(backend=InMemorySecretBackend())
    vault.save_key("custom", "secret-123", base_url="https://gw.example.com/v1")

    assert vault.get_key("custom", base_url="https://gw.example.com/v1/") == "secret-123"
    # Different host cannot read the bound key!
    assert vault.get_key("custom", base_url="https://evil.example.com/v1") is None

    with pytest.raises(ValueError):
        vault.save_key("custom", "secret-123", base_url="")

    vault.delete_key("custom")
    assert vault.get_key("custom", base_url="https://gw.example.com/v1") is None
