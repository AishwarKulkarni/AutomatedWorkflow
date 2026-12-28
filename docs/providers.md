# Providers and configuration

Notch uses `LLMClient` ([src/agent/llm_client.py](../src/agent/llm_client.py)) to stream OpenAI-compatible `/chat/completions` requests to **Groq**, **OpenRouter**, or **Gemini API**.

## Supported providers

Defined in [src/agent/providers.py](../src/agent/providers.py):

| Provider | Endpoint | Key env var | Model env var | Built-in models |
| --- | --- | --- | --- | --- |
| **Groq** | `https://api.groq.com/openai/v1/chat/completions` | `GROQ_API_KEY` | `GROQ_MODEL` | `llama-3.3-70b-versatile`, `llama-3.1-8b-instant` |
| **OpenRouter** | `https://openrouter.ai/api/v1/chat/completions` | `OPENROUTER_API_KEY` | `OPENROUTER_MODEL` | `openai/gpt-4.1-mini`, `google/gemini-3.1-flash-lite` |
| **Gemini API** | `https://generativelanguage.googleapis.com/v1beta/openai/chat/completions` | `GEMINI_API_KEY` | `GEMINI_MODEL` | `gemini-3.1-flash-lite`, `gemini-3.5-flash-lite` |

## Configuring `src/.env`

Create `src/.env` (ignored by Git):

```env
GROQ_API_KEY=
GROQ_MODEL=llama-3.3-70b-versatile

OPENROUTER_API_KEY=
OPENROUTER_MODEL=openai/gpt-4.1-mini

GEMINI_API_KEY=
GEMINI_MODEL=gemini-3.1-flash-lite
GEMINI_REASONING_EFFORT=
```

Optional runtime variables:

```env
NOTCH_DISABLED_CAPABILITIES=
NOTCH_LOG_LEVEL=INFO
NOTCH_TIMING=
```

## Vision and reasoning notes

- **Vision (`capture_screen`):** Requires a vision-capable model (such as Gemini or OpenRouter multimodal models) to inspect screenshots attached during a `Turn`.
- **Reasoning metadata:** `LLMClient` preserves Gemini thought signatures and OpenRouter reasoning details across tool-call rounds.
- **Retries and errors:** Bounded HTTP 429 retries and request timeouts prevent hangs and return structured errors instead of crashing the UI.
