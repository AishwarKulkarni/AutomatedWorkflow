<!-- Please start the title with one of these:
[BUG]       a bug fix
[FEATURE]   a new feature or capability
[UI]        a visual or Atomic Design change
[DOCS]      documentation updates
[TEST]      test-only changes
-->

## What changed?

<!-- Link the issue if applicable. Summarize the old and new behavior. -->

## What did you verify?

<!-- Paste `pytest` results and any manual Windows checks performed (use synthetic data). -->

## Checklist

- [ ] `pytest` passes locally.
- [ ] `Guarded Action` safety (`guarded=True`) is preserved for `run_command`, `write_file`, and any new mutating/destructive tools.
- [ ] UI changes follow [DESIGN.md](DESIGN.md) and Atomic Design boundaries in `src/ui/`.
- [ ] No secrets (`src/.env`), personal screenshots, or `conversations/` logs are included.
- [ ] Updated all affected docs per the Documentation Maintenance table in [AGENTS.md](AGENTS.md) (`CONTEXT.md`, `PRODUCT.md`, `DESIGN.md`, `design/*`, `docs/*`, `SECURITY.md`, `README.md`, `GLOSSARY.md`).
