"""Opensky-matching provider model catalog, live model discovery, and helper lookups."""

from __future__ import annotations

import json
import re
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable

from core.secrets import scrub_text
from providers.base import ProviderError
from providers.custom import is_ollama_cloud_model, validate_gateway_url
from providers.stream import open_no_redirect, read_capped_utf8

MAX_BROWSED_MODELS = 60

_UNLIKELY_MODEL_RE = re.compile(
    r"embed|whisper|tts|rerank|moderation|dall-e|speech|guard|imagen|veo|\baqa\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ModelOption:
    connection: str
    id: str
    name: str
    detail: str
    live: bool = False
    badge: str = ""


# Curated models mirroring Opensky/app/ai.js
PROVIDER_MODELS: dict[str, tuple[ModelOption, ...]] = {
    "openai": (
        ModelOption(
            connection="openai",
            id="gpt-6.1-terra",
            name="GPT-6.1 Terra",
            detail="Sees your screen well. Billed separately from ChatGPT.",
        ),
        ModelOption(
            connection="openai",
            id="gpt-6.2-sol",
            name="GPT-6.2 Sol",
            detail="Better at long tasks. Costs more.",
        ),
        ModelOption(
            connection="openai",
            id="gpt-realtime-2.1",
            name="GPT Realtime 2.1",
            detail="Hears you directly, so your voice goes to OpenAI.",
            live=True,
        ),
    ),
    "gemini": (
        ModelOption(
            connection="gemini",
            id="gemini-4-neon",
            name="Gemini 4 Neon",
            detail="Your voice stays on this computer.",
        ),
        ModelOption(
            connection="gemini",
            id="gemini-4-live",
            name="Gemini 4 Live",
            detail="Follows along live. Your voice and screen go to Google.",
            live=True,
        ),
        ModelOption(
            connection="gemini",
            id="gemini-3.8-live",
            name="Gemini 3.8 Live",
            detail="The earlier version. Also hears you directly.",
            live=True,
        ),
    ),
    "openrouter": (
        ModelOption(
            connection="openrouter",
            id="openai/gpt-6.1-terra",
            name="GPT-6.1 Terra",
            detail="Sees your screen well, and answers quickly.",
        ),
        ModelOption(
            connection="openrouter",
            id="anthropic/claude-haiku-5.5",
            name="Claude Haiku 5.5",
            detail="Anthropic's small, quick model.",
        ),
        ModelOption(
            connection="openrouter",
            id="google/gemini-4-neon",
            name="Gemini 4 Neon",
            detail="Google's quick model.",
        ),
        ModelOption(
            connection="openrouter",
            id="google/gemini-3.8-live",
            name="Gemini 3.8 Live",
            detail="Your voice and screen go to OpenRouter and Google.",
            live=True,
        ),
    ),
    "chatgpt": (
        ModelOption(
            connection="chatgpt",
            id="gpt-6.1-terra",
            name="GPT-6.1 Terra",
            detail="Quick, and sees your screen well.",
        ),
        ModelOption(
            connection="chatgpt",
            id="gpt-6.2-sol",
            name="GPT-6.2 Sol",
            detail="Better at long tasks. Uses more of your plan.",
        ),
        ModelOption(
            connection="chatgpt",
            id="gpt-6.3-astra",
            name="GPT-6.3 Astra",
            detail="The most capable. Uses the most of your plan.",
        ),
    ),
    "here": (
        ModelOption(
            connection="here",
            id="qwen3-vl-2b",
            name="Qwen3-VL 2B",
            detail="Private and free. Runs on this PC.",
        ),
    ),
    "custom": (),
}

from providers.gateways import GATEWAYS
for _id, (_name, _endpoint, _default) in GATEWAYS.items():
    PROVIDER_MODELS[_id] = (ModelOption(_id, _default, _name, "API usage is billed by this provider."),)

BROWSABLE_PROVIDERS = frozenset({"openai", "openrouter", "gemini", "chatgpt", "custom", *GATEWAYS})

PROVIDER_DISPLAY_NAMES: dict[str, str] = {
    "openai": "OpenAI",
    "gemini": "Google",
    "openrouter": "OpenRouter",
    "chatgpt": "ChatGPT",
    "here": "On-device AI",
    "custom": "Ollama / Custom Server",
    **{key: value[0] for key, value in GATEWAYS.items()},
}

_KNOWN_BY_ID: dict[str, str] = {
    m.id: m.name for opts in PROVIDER_MODELS.values() for m in opts
}


def model_display_name(model_id: str) -> str:
    """Return friendly name for a known model ID, otherwise the raw ID."""
    return _KNOWN_BY_ID.get(model_id, model_id or "")


def live_pair_for(provider_id: str) -> tuple[ModelOption, ModelOption] | None:
    """Return (quiet_model, live_model) if the provider supports both."""
    opts = PROVIDER_MODELS.get(provider_id, ())
    quiet = next((m for m in opts if not m.live), None)
    live = next((m for m in opts if m.live), None)
    if quiet is not None and live is not None:
        return (quiet, live)
    return None


def is_live_model(provider_id: str, model_id: str) -> bool:
    return any(m.id == model_id and m.live for m in PROVIDER_MODELS.get(provider_id, ()))


def curated_models_for(provider_id: str, current_model: str = "") -> list[ModelOption]:
    """Mirror Opensky's Settings > AI model list, including 'Suggested' and custom selection."""
    raw = list(PROVIDER_MODELS.get(provider_id, ()))
    is_current_live = is_live_model(provider_id, current_model)
    # Show non-live models, plus the currently selected live model if active (Opensky settings.js:210)
    shown = [m for m in raw if not m.live or m.id == current_model]

    out: list[ModelOption] = []
    for idx, opt in enumerate(shown):
        badge = "Suggested" if (idx == 0 and len(shown) > 1 and not is_current_live) else ""
        out.append(
            ModelOption(
                connection=opt.connection,
                id=opt.id,
                name=opt.name,
                detail=opt.detail,
                live=opt.live,
                badge=badge,
            )
        )

    if current_model and not any(m.id == current_model for m in out):
        out.append(
            ModelOption(
                connection=provider_id,
                id=current_model,
                name=model_display_name(current_model),
                detail="The one you chose",
                live=is_current_live,
            )
        )
    return out


def default_model_for(provider_id: str) -> str:
    opts = PROVIDER_MODELS.get(provider_id, ())
    quiet = next((m for m in opts if not m.live), None)
    return quiet.id if quiet is not None else (opts[0].id if opts else "")


def filter_models(models: list[ModelOption], query: str, *, limit: int = MAX_BROWSED_MODELS) -> list[ModelOption]:
    """Filter browsed models case-insensitively by ID or name, capped at 60 results."""
    needle = (query or "").strip().lower()
    if not needle:
        return models[:limit]
    return [
        m for m in models
        if needle in m.id.lower() or needle in m.name.lower()
    ][:limit]


def _get_json(
    url: str,
    *,
    api_key: str | None = None,
    extra_headers: dict[str, str] | None = None,
    opener: Callable[..., Any] | None = None,
    timeout_s: float = 10.0,
) -> Any:
    headers = {"Accept": "application/json"}
    if extra_headers:
        headers.update(extra_headers)
    elif api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(url, headers=headers, method="GET")
    open_fn = opener or (lambda r, timeout: open_no_redirect(r, timeout_s=timeout))
    try:
        with open_fn(req, timeout_s) as resp:
            raw = read_capped_utf8(iter(lambda: resp.read(32 * 1024), b""))
    except ProviderError:
        raise
    except Exception as exc:
        raise ProviderError(scrub_text(str(exc))) from exc
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ProviderError(f"Malformed model list JSON: {exc}") from exc


def fetch_provider_models(
    provider_id: str,
    *,
    api_key: str | None = None,
    custom_base_url: str = "",
    opener: Callable[..., Any] | None = None,
) -> list[ModelOption]:
    """Fetch live vision-capable model catalog for OpenRouter, Custom/Ollama, or ChatGPT."""
    pid = (provider_id or "").strip().lower()

    if pid == "openai":
        data = _get_json("https://api.openai.com/v1/models", api_key=api_key, opener=opener)
        return [
            ModelOption(pid, item["id"], model_display_name(item["id"]), "Use Test connection to verify image support.")
            for item in data.get("data", []) if isinstance(item, dict) and item.get("id")
            and not _UNLIKELY_MODEL_RE.search(item["id"]) and "realtime" not in item["id"]
        ]

    if pid == "openrouter":
        data = _get_json("https://openrouter.ai/api/v1/models", api_key=api_key, opener=opener)
        items = data.get("data") if isinstance(data, dict) else []
        out: list[ModelOption] = []
        for entry in items or []:
            if not isinstance(entry, dict):
                continue
            mid = str(entry.get("id") or "").strip()
            if not mid or _UNLIKELY_MODEL_RE.search(mid):
                continue
            arch = entry.get("architecture") or {}
            input_mods = arch.get("input_modalities")
            # Keep only vision-capable models when modality metadata is present
            if isinstance(input_mods, list) and "image" not in [str(x).lower() for x in input_mods]:
                continue
            name = model_display_name(mid)
            if name == mid and isinstance(entry.get("name"), str) and entry["name"].strip():
                name = entry["name"].strip()
            detail = "" if name == mid else mid
            out.append(ModelOption(connection="openrouter", id=mid, name=name, detail=detail))
        return out

    if pid in GATEWAYS:
        _, endpoint, _ = GATEWAYS[pid]
        data = _get_json(endpoint.rsplit("/", 1)[0] + "/models", api_key=api_key, opener=opener)
        return [
            ModelOption(pid, entry["id"], str(entry.get("name") or entry["id"]), "")
            for entry in data.get("data", []) if isinstance(entry, dict) and entry.get("id")
            and not _UNLIKELY_MODEL_RE.search(entry["id"])
            and "image" in (entry.get("input_modalities") or entry.get("modalities", {}).get("input") or [])
        ]

    if pid == "gemini":
        if not api_key:
            raise ProviderError("Add a Google Gemini API key in Settings > Your AI first.")
        data = _get_json(
            "https://generativelanguage.googleapis.com/v1beta/models",
            extra_headers={"x-goog-api-key": api_key},
            opener=opener,
        )
        items = data.get("models") if isinstance(data, dict) else []
        out = []
        for entry in items or []:
            if not isinstance(entry, dict):
                continue
            methods = entry.get("supportedGenerationMethods") or []
            if "generateContent" not in methods:
                continue
            raw_name = str(entry.get("name") or "").strip()
            mid = raw_name.removeprefix("models/").strip()
            if not mid or _UNLIKELY_MODEL_RE.search(mid):
                continue
            display = str(entry.get("displayName") or "").strip() or model_display_name(mid)
            detail = "" if display == mid else mid
            out.append(ModelOption(connection="gemini", id=mid, name=display, detail=detail))
        return out

    if pid == "custom":
        root, _warn = validate_gateway_url(custom_base_url)
        # Prefer OpenAI-compatible /v1/models; fall back to Ollama /api/tags
        models_url = f"{root}/models" if root.endswith("/v1") else f"{root}/v1/models"
        try:
            data = _get_json(models_url, api_key=api_key, opener=opener)
            entries = data.get("data") if isinstance(data, dict) else []
        except ProviderError:
            ollama_root = root[:-3] if root.endswith("/v1") else root
            data = _get_json(f"{ollama_root}/api/tags", api_key=api_key, opener=opener)
            entries = data.get("models") if isinstance(data, dict) else []

        out = []
        for entry in entries or []:
            if not isinstance(entry, dict):
                continue
            if is_ollama_cloud_model(entry):
                continue
            mid = str(entry.get("id") or entry.get("name") or "").strip()
            if not mid or _UNLIKELY_MODEL_RE.search(mid):
                continue
            out.append(ModelOption(connection="custom", id=mid, name=model_display_name(mid), detail=""))
        return out

    if pid == "chatgpt":
        return list(PROVIDER_MODELS["chatgpt"])

    return list(PROVIDER_MODELS.get(pid, ()))
