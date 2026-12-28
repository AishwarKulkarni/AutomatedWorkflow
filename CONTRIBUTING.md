# Contributing to Notch

Thanks for contributing to **Notch**. Keep changes small, focused, and aligned with the architectural rules in [AGENTS.md](AGENTS.md).

## Local setup

Notch targets **Windows 10/11** and **Python 3.10+** (tested on Python 3.13).

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Run the test suite:

```powershell
pytest
```

Launch Notch:

```powershell
.\run_notch.bat
```

## Find your way around

New here? Start with [PRODUCT.md](PRODUCT.md) and [CONTEXT.md](CONTEXT.md).

| Area | Start here |
| --- | --- |
| ReAct loop & turn lifecycle | [src/agent/agent.py](src/agent/agent.py) |
| Context compaction | [src/agent/context.py](src/agent/context.py) |
| LLM streaming & retries | [src/agent/llm_client.py](src/agent/llm_client.py) |
| Providers & models | [src/agent/providers.py](src/agent/providers.py) |
| Prompts & persona | [src/agent/prompts.py](src/agent/prompts.py) |
| Session Memory, App Notes & transcripts | [src/agent/memory_manager.py](src/agent/memory_manager.py), [src/agent/app_notes.py](src/agent/app_notes.py), [src/agent/transcript.py](src/agent/transcript.py) |
| Plug-and-play capabilities | [src/capabilities/](src/capabilities/) (see [README](src/capabilities/README.md)) |
| Freefall-ported Windows automation | [src/automation/engine.py](src/automation/engine.py), `win32.py`, `safety.py`, `elements.py`, `uia_driver.py`, `input_bg.py`, `input_drive.py`, `capture.py`, `clipboard.py`, `app_locator.py`, `system_tools.py` |
| Voice STT / TTS / audio | [src/voice/transcriber.py](src/voice/transcriber.py), [tts.py](src/voice/tts.py), [audio_utils.py](src/voice/audio_utils.py) |
| Atomic Design UI | [src/ui/tokens.py](src/ui/tokens.py), `atoms/`, `molecules/`, `organisms/`, `templates/`, `ui.py` |
| Design rules & flows | [DESIGN.md](DESIGN.md), [design/COMPONENTS.md](design/COMPONENTS.md), [design/FLOWS.md](design/FLOWS.md) |
| Hotkeys & Win32 focus | [src/utils/utils.py](src/utils/utils.py) |

## Adding a capability

1. Create a standalone module in `src/capabilities/` exporting `CAPABILITY = Capability(...)` (or `CAPABILITIES`).
2. Put any low-level OS/Win32/UIA code in `src/automation/` and keep the capability module focused on the agent-facing tool contract.
3. If the tool mutates files, runs shell commands, or has destructive impact, set `guarded=True` and provide `guarded_description_formatter`.
4. Do **not** add schemas, status `if/elif` chains, or dispatch branches to `agent.py` or `tools.py`.
5. Add unit tests in `tests/test_capabilities.py` (or a dedicated test file).

See [src/capabilities/README.md](src/capabilities/README.md) for a minimal template.

## Changing the UI

1. Read [DESIGN.md](DESIGN.md) and check [design/COMPONENTS.md](design/COMPONENTS.md) and [design/FLOWS.md](design/FLOWS.md).
2. Add or update colors, fonts, or dimensions in [src/ui/tokens.py](src/ui/tokens.py) (and keep [design/tokens.json](design/tokens.json) in sync).
3. Respect import boundaries (`atoms/` → only `PyQt6` + `ui.tokens`; `organisms/` → no direct service instantiation).
4. Verify with `pytest tests/test_atomic_ui.py tests/test_ui.py`.

## Before opening a pull request

- Run `pytest` and report the result.
- Keep `Guarded Action` protection intact on `run_command`, `write_file`, and any new mutating tools.
- Never commit API keys (`src/.env`), personal screenshots, or `conversations/` logs.
- Keep spoken prompts plain text (no markdown).
- Update [CONTEXT.md](CONTEXT.md) (and [GLOSSARY.md](GLOSSARY.md) if domain terms change) whenever features, dependencies, tools, or architectural boundaries change.
- Update [PRODUCT.md](PRODUCT.md) if a feature rule changes.
