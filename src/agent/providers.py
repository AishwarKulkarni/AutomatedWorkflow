import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Provider:
    name: str
    api_url: str
    env_prefix: str
    models: tuple[str, ...]

    @property
    def key_variable(self) -> str:
        return f"{self.env_prefix}_API_KEY"

    @property
    def model_variable(self) -> str:
        return f"{self.env_prefix}_MODEL"

    def api_key(self) -> str:
        return os.getenv(self.key_variable, "").strip()

    def configured_model(self) -> str:
        return os.getenv(self.model_variable, "").strip()


PROVIDERS = {
    "groq": Provider(
        "Groq", "https://api.groq.com/openai/v1/chat/completions", "GROQ",
        ("llama-3.3-70b-versatile", "llama-3.1-8b-instant"),
    ),
    "openrouter": Provider(
        "OpenRouter", "https://openrouter.ai/api/v1/chat/completions", "OPENROUTER",
        ("openai/gpt-4.1-mini", "google/gemini-3.1-flash-lite"),
    ),
    "gemini": Provider(
        "Gemini API", "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", "GEMINI",
        ("gemini-3.1-flash-lite", "gemini-3.5-flash-lite"),
    ),
}
