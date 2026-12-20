"""Windows Credential Manager secret vault (zero plaintext fallback) and env scrubbing."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import re
import sys
from abc import ABC, abstractmethod

CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2
CRED_PREFIX = "Notch/"

_KNOWN_ENV_KEYS = (
    "OPENAI_API_KEY",
    "GEMINI_API_KEY",
    "OPENROUTER_API_KEY",
    "NOTCH_CUSTOM_API_KEY",
)

_SECRET_REDACTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)(authorization\s*:\s*bearer\s+)\S+"),
    re.compile(r"(?i)(api[_-]?key[=:]\s*)\S+"),
    re.compile(r"\b(?:sk-[A-Za-z0-9_-]{8,}|AIza[0-9A-Za-z_-]{16,}|gh[pousr]_[A-Za-z0-9]{12,})\b"),
    re.compile(r"(?i)(wss?://[^?\s]+)\?[^\s]+"),
)


def scrub_text(text: str) -> str:
    """Remove auth headers, API keys, and WS query tokens from logs/errors."""
    out = text or ""
    for pat in _SECRET_REDACTION_PATTERNS:
        out = pat.sub(lambda m: (m.group(1) + "[redacted]") if m.lastindex else "[redacted]", out)
    return out


def take_provider_env(env: dict[str, str] | None = None) -> dict[str, str]:
    """Capture known provider API keys into memory and delete all *_API_KEY vars from env."""
    target = os.environ if env is None else env
    captured: dict[str, str] = {}
    for key in list(target.keys()):
        if key in _KNOWN_ENV_KEYS or key.upper().endswith("_API_KEY"):
            val = target.pop(key)
            if val:
                captured[key] = val
    return captured


def scrubbed_child_env(env: dict[str, str] | None = None) -> dict[str, str]:
    """Return a copy of env with every *_API_KEY variable removed."""
    source = os.environ if env is None else env
    return {k: v for k, v in source.items() if not k.upper().endswith("_API_KEY")}


def bind_custom_gateway_secret(base_url: str, key: str) -> str:
    """Bind a custom gateway key to its normalized base URL to prevent host-swap leakage."""
    norm = base_url.strip().rstrip("/")
    return f"{norm}\n{key}"


def unbind_custom_gateway_secret(stored: str, expected_base_url: str) -> str | None:
    """Extract key only if it matches the exact normalized base URL."""
    if not stored or "\n" not in stored:
        return None
    bound_url, key = stored.split("\n", 1)
    if bound_url != expected_base_url.strip().rstrip("/"):
        return None
    return key or None


class SecretBackend(ABC):
    @abstractmethod
    def set(self, slot: str, value: str) -> None: ...

    @abstractmethod
    def get(self, slot: str) -> str | None: ...

    @abstractmethod
    def delete(self, slot: str) -> None: ...


class _CREDENTIALW(ctypes.Structure):
    _fields_ = [
        ("Flags", wt.DWORD),
        ("Type", wt.DWORD),
        ("TargetName", wt.LPWSTR),
        ("Comment", wt.LPWSTR),
        ("LastWritten", wt.FILETIME),
        ("CredentialBlobSize", wt.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_byte)),
        ("Persist", wt.DWORD),
        ("AttributeCount", wt.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wt.LPWSTR),
        ("UserName", wt.LPWSTR),
    ]


class WindowsCredentialBackend(SecretBackend):
    """Zero-dependency Windows Credential Manager backend via advapi32."""

    def _require_win32(self) -> None:
        if sys.platform != "win32":
            raise RuntimeError("Windows Credential Manager is only available on Windows.")

    def set(self, slot: str, value: str) -> None:
        self._require_win32()
        advapi32 = ctypes.windll.advapi32
        target = CRED_PREFIX + slot
        blob = value.encode("utf-16-le")
        buf = (ctypes.c_byte * len(blob)).from_buffer_copy(blob) if blob else (ctypes.c_byte * 1)()
        cred = _CREDENTIALW(
            Flags=0,
            Type=CRED_TYPE_GENERIC,
            TargetName=target,
            Comment="Notch API credential",
            CredentialBlobSize=len(blob),
            CredentialBlob=buf if blob else None,
            Persist=CRED_PERSIST_LOCAL_MACHINE,
            AttributeCount=0,
            Attributes=None,
            TargetAlias=None,
            UserName="Notch",
        )
        if not advapi32.CredWriteW(ctypes.byref(cred), 0):
            raise RuntimeError("Could not save credential to Windows Credential Manager.")

    def get(self, slot: str) -> str | None:
        self._require_win32()
        advapi32 = ctypes.windll.advapi32
        target = CRED_PREFIX + slot
        pcred = ctypes.POINTER(_CREDENTIALW)()
        if not advapi32.CredReadW(target, CRED_TYPE_GENERIC, 0, ctypes.byref(pcred)):
            return None
        try:
            cred = pcred.contents
            if not cred.CredentialBlob or cred.CredentialBlobSize == 0:
                return None
            raw = ctypes.string_at(cred.CredentialBlob, cred.CredentialBlobSize)
            return raw.decode("utf-16-le")
        finally:
            advapi32.CredFree(pcred)

    def delete(self, slot: str) -> None:
        self._require_win32()
        ctypes.windll.advapi32.CredDeleteW(CRED_PREFIX + slot, CRED_TYPE_GENERIC, 0)


class InMemorySecretBackend(SecretBackend):
    """Test-only ephemeral secret backend (never writes to disk)."""

    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    def set(self, slot: str, value: str) -> None:
        self._data[slot] = value

    def get(self, slot: str) -> str | None:
        return self._data.get(slot)

    def delete(self, slot: str) -> None:
        self._data.pop(slot, None)


class SecretVault:
    """High-level API key vault — zero plaintext fallback allowed."""

    def __init__(self, backend: SecretBackend | None = None) -> None:
        self._backend = backend if backend is not None else WindowsCredentialBackend()

    def save_key(self, provider: str, key: str, *, base_url: str = "") -> None:
        cleaned = (key or "").strip()
        if not cleaned:
            raise ValueError("API key cannot be empty.")
        if provider == "custom":
            if not base_url.strip():
                raise ValueError("Custom gateway key requires a base URL.")
            payload = bind_custom_gateway_secret(base_url, cleaned)
            self._backend.set("custom", payload)
            return
        self._backend.set(provider, cleaned)

    def get_key(self, provider: str, *, base_url: str = "") -> str | None:
        raw = self._backend.get(provider)
        if not raw:
            return None
        if provider == "custom":
            return unbind_custom_gateway_secret(raw, base_url)
        return raw

    def delete_key(self, provider: str) -> None:
        self._backend.delete(provider)
