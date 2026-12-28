# Notch Jarvis

Core domain vocabulary for how Notch listens to the user, takes desktop actions, and preserves personal context.

## Language

**Turn**:
A single user request (via voice or text) processed through the agent loop until Notch delivers a spoken/chat response or pauses for approval.
_Avoid_: Task, simple task, planned task, job

**Guarded Action**:
A proposed action with destructive, system-mutating, or external impact that pauses execution until the user explicitly approves it.
_Avoid_: Gated action, plan step

**Session Memory**:
Durable user facts and preferences distilled from completed chats and persisted in `conversations/Memory.md` across conversations.
_Avoid_: Context window, chat log

**App Notes**:
Short, bounded plain-text instructions scoped to a single Windows application and stored in `conversations/app-notes.json`. Injected only when that app is active, and never allowed to override safety confirmations.
_Avoid_: Global prompt rules, app guide gate
