# Running, testing, and packaging

## Running from source

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
.\run_notch.bat
```

Or launch directly with the virtual environment Python:

```powershell
.\venv\Scripts\python.exe src\main.py
```

## Running tests

```powershell
pytest
```

Targeted test suites:

| Command | Covers |
| --- | --- |
| `pytest tests/test_agent.py` | ReAct loop, context compaction, `Guarded Action` pause/resume |
| `pytest tests/test_capabilities.py` | Capability auto-discovery, schemas, and disabling |
| `pytest tests/test_desktop_tools.py` | Desktop, browser, and system tool wrappers |
| `pytest tests/test_memory_manager.py` | `Session Memory` loading and distillation |
| `pytest tests/test_atomic_ui.py` | Atomic Design layer import boundaries |
| `pytest tests/test_ui.py` | Floating UI shell and interaction behavior |
| `pytest tests/test_voice_pipeline.py` | STT, VAD, AEC3, and stop-phrase pipeline |

## Packaged Windows artifacts

Pre-built Windows artifacts are output to `dist/`:

- `dist/Notch/Notch.exe` — Main GUI application
- `dist/Notch/NotchCLI.exe` — CLI entrypoint
- `dist/Notch-Setup.exe` — Windows installer
- `dist/Notch-Windows-x64.zip` — Portable archive
- `dist/SHA256SUMS.txt` — SHA-256 checksums for release artifacts
