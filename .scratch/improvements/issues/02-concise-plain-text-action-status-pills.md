# 02: Concise Plain-Text Action Status Pills

**What to build:**
When the assistant executes workflows or automation steps, render short, plain-text status indicators in the user interface. These status pills communicate current action states (such as reading workflow guides or dispatching actions) clearly and concisely without emojis.

**Blocked by:** None (can start immediately)

**Status:** done

- [x] Emit concise status events during tool execution phases (`read_workflow`, `execute_actions`).
- [x] Render lightweight visual status pills in the UI with minimal, plain-text descriptions (e.g., `Reading guide`, `Focusing app`, `Executing actions`).
- [x] Ensure status pill text contains strictly zero emojis.
- [x] Automatically dismiss or transition pills to a subtle completion state once execution finishes.
