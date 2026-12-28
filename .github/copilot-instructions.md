Follow [AGENTS.md](../AGENTS.md) and [SECURITY.md](../SECURITY.md) before editing code in Notch.

- Preserve the single-model ReAct loop and plug-and-play `src/capabilities/` auto-discovery — never add hardcoded tool schemas or dispatch branches to `src/agent/agent.py` or `src/agent/tools.py`.
- Keep `run_command`, `write_file`, and any new mutating/destructive tools marked `guarded=True` with a `guarded_description_formatter`.
- Preserve Atomic Design boundaries under `src/ui/` (`tokens.py` -> `atoms/` -> `molecules/` -> `organisms/` -> `templates/` -> `ui.py`).
- Keep spoken LLM outputs plain text (no markdown).
- Run `pytest` for code changes and update every affected doc per the Documentation Maintenance table in [AGENTS.md](../AGENTS.md) (`CONTEXT.md`, `PRODUCT.md`, `DESIGN.md`, `design/*`, `docs/*`, `SECURITY.md`, `README.md`, `GLOSSARY.md`).
