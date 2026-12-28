"""Capability: Manage Freefall-style per-app notes scoped to one Windows app."""

from __future__ import annotations

from typing import Any

from agent.app_notes import AppNotes, AppNotesError
from capabilities.base import Capability, CapabilityContext, CapabilityTool
from config import DEFAULT_APP_NOTES_PATH


def _status_app_notes(args: dict[str, Any]) -> tuple[str, str]:
    action = str(args.get("action") or "list").strip().lower()
    if action == "add":
        return ("Saving app note...", "Saving")
    if action in ("remove", "clear"):
        return ("Updating app notes...", "Updating")
    return ("Checking app notes...", "Checking")


def _handle_app_notes(args: dict[str, Any], _ctx: CapabilityContext) -> dict[str, Any]:
    store = AppNotes(DEFAULT_APP_NOTES_PATH)
    action = str(args.get("action") or "list").strip().lower()
    app = str(args.get("app") or "").strip()
    note = str(args.get("note") or "").strip()

    try:
        if action == "list":
            return {"success": True, "apps": store.all()}
        if action == "get":
            found = store.for_app(app)
            if found is None:
                return {"success": True, "app": app, "notes": []}
            stored_app, lines = found
            return {"success": True, "app": stored_app, "notes": lines}
        if action == "add":
            stored_app, lines = store.add(app, note)
            return {"success": True, "app": stored_app, "notes": lines}
        if action == "remove":
            removed = store.remove(app)
            return {"success": True, "removed": removed}
        if action == "clear":
            store.clear()
            return {"success": True, "cleared": True}
        return {"success": False, "error": f"Unknown app_notes action '{action}'."}
    except AppNotesError as exc:
        return {"success": False, "error": str(exc)}


CAPABILITY = Capability(
    name="app_notes",
    description="Store and query short per-app instructions scoped to a single Windows application.",
    tools=(
        CapabilityTool(
            name="app_notes",
            description=(
                "Manage per-app notes stored in conversations/app-notes.json "
                "(max 10 apps, 5 notes per app, 200 chars per note). Notes apply only while "
                "that app is active and never override safety confirmations."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["list", "get", "add", "remove", "clear"],
                        "description": "Operation to perform.",
                    },
                    "app": {
                        "type": "string",
                        "description": "Application name (e.g. 'Notepad', 'Brave', 'Mail').",
                    },
                    "note": {
                        "type": "string",
                        "description": "Single-line plain-text instruction when action='add'.",
                    },
                },
                "required": ["action"],
            },
            handler=_handle_app_notes,
            status_formatter=_status_app_notes,
        ),
    ),
)
