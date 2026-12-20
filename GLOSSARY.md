# Notch

Notch is a Windows-first AI desktop agent implemented in Python and PyQt6 as a persistent, always-on-top Dynamic Island with expressive Eyes.

## Language

### Product & Surfaces

**Notch**:
The Python desktop agent product itself.
_Avoid_: NotchAI, Opensky

**Opensky**:
The read-only Electron reference codebase used to design Notch's capabilities, safety model, and behaviors.
_Avoid_: Notch clone, upstream Notch

**Dynamic Island**:
Notch's always-on-top floating window that morphs between the Collapsed View and the Expanded View.
_Avoid_: command bar, notch bar, floating toolbar

**Collapsed View**:
The compact resting pill showing only the animated Eyes, which can also listen directly via the voice toggle; during an active Task, hovering reveals an external Stop Circle to the right of the pill.
_Avoid_: idle bar, mini mode

**Expanded View**:
The open Dynamic Island hosting Chat, Workflows, Settings, and Setup.
_Avoid_: popup window, main window

**Stop Circle**:
The external cancel control rendered outside the right edge of the Collapsed View only while hovering during an active Task.
_Avoid_: abort icon, close button

**Pointer Reply Box**:
A compact, click-through, 3-line auto-scrolling caption box shown beside the user's cursor when a text reply arrives in Collapsed View, fading out shortly after the reply completes.
_Avoid_: tooltip, cursor popup, floating chat

**Screen Overlay**:
The separate transparent click-through window that renders Marks, Numbered Controls, and Notch's Virtual Pointer.
_Avoid_: HUD, drawing layer

**Approval Sheet**:
The separate non-focusable, always-on-top confirmation window shown before risky Actions so the Expanded View cannot approve its own requests.
_Avoid_: dialog, popup, confirm bar

### Execution & Safety

**Task**:
A single active turn of work from a user's spoken or typed request through its final Action or reply.
_Avoid_: job, run, session

**Action**:
One of the 14 discrete desktop operations (pointer, keyboard, app launch, capture, recording, wait, or overlay mark) executed locally or requested by an AI model.
_Avoid_: tool call, step, command (when referring to model output)

**Local Command**:
An exact spoken or typed phrase executed directly on-device without sending a screenshot or prompt to an AI model.
_Avoid_: built-in shortcut, macro

**Workflow**:
A saved, named sequence of Local Commands with optional fill-in placeholders.
_Avoid_: script, macro, routine

**Virtual Pointer**:
Notch's own rendered pointer on the Screen Overlay, allowing the user's physical mouse to move freely while Tasks run.
_Avoid_: ghost cursor, fake mouse

**Numbered Control**:
A foreground UI element assigned a temporary local badge number for review-gated selection by number.
_Avoid_: labeled button, indexed widget

**Approval Policy**:
The user-chosen rule controlling when Notch displays the Approval Sheet before Actions (`Only when it matters`, `Every click and keystroke`, or `Never`).
_Avoid_: permission level, safety mode
