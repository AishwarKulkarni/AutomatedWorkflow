# Open ReAct Jarvis Over Gated Task Planner

Status: accepted

We replaced the `App Guide` gate (`instructions/*.md`), `ahk_manifest.md` allowlist, `plan_task` / `plan_verification.py` state machine, and `run_subagent` delegation mode with a single open ReAct tool loop and `Guarded Action` confirmation.

## Considered Options

- **Gated planner + subagent (rejected):** Enforced strict per-app markdown guides, formal step verification checks, and an optional secondary OpenRouter tool subagent, growing `agent.py` to 1,544 lines and blocking unlisted Windows apps.
- **Open ReAct loop + Guarded Actions (chosen):** Lets one active model inspect live UI/screen state and drive any Windows application directly, pausing for user approval only before destructive or external-impact actions.

## Consequences

- `instructions/`, `workflow_manager.py`, `plan_verification.py`, `ahk_manifest.md`, and the subagent settings/delegation path will be removed.
- Safety shifts from pre-approved static app catalogs to runtime `Guarded Action` pauses and prompt-level confirmation before risky UI actions (sending, deleting, purchasing).
