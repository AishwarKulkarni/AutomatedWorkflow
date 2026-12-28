# Governance

This document describes how decisions are made and changes are reviewed in **Notch**.

## Principles

1. **User control and safety first.** `Guarded Action` protections (`run_command`, `write_file`) and local stop phrases take priority over convenience or speed.
2. **Simplicity over abstraction.** Prefer the single-model ReAct loop, pure-Python Windows drivers, and plug-and-play `src/capabilities/` modules over complex daemons or planner state machines.
3. **Architecture boundaries matter.** Atomic Design (`src/ui/`) and capability auto-discovery (`src/capabilities/`) are enforced by convention and tests.
4. **Keep docs truthful.** Update [CONTEXT.md](CONTEXT.md), [PRODUCT.md](PRODUCT.md), and [GLOSSARY.md](GLOSSARY.md) alongside behavior or architecture changes.

## Decision making

- Significant architectural changes are recorded as Architecture Decision Records (ADRs) in [docs/adr/](docs/adr/).
- Changes are proposed and reviewed through pull requests referencing the relevant rules in [AGENTS.md](AGENTS.md), [PRODUCT.md](PRODUCT.md), [DESIGN.md](DESIGN.md), and [SECURITY.md](SECURITY.md).
- Maintainers handle final reviews, merges, and releases.

## Security reports

Report suspected security vulnerabilities, approval bypasses, or leaked credentials privately according to [SECURITY.md](SECURITY.md).
