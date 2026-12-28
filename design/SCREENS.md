# Every screen and state

Inventory of Notch's floating UI states across collapsed pill and expanded panel modes. See [FLOWS.md](FLOWS.md) for transitions and [DESIGN.md](../DESIGN.md) for design rules.

## Collapsed states (`170–180 × 60 px`)

### Collapsed Idle

`collapsed-idle` · Minimal dark floating pill (`COLLAPSED_IDLE_WIDTH = 170`) resting at `NOTCH_TOP_MARGIN = 4` from the top center of the screen when Notch is waiting in the background.

### Collapsed Listening

`collapsed-listening` · Pill widens slightly (`COLLAPSED_ACTIVE_WIDTH = 180`) and animates `WaveWidget` while hands-free voice listening is active.

### Collapsed Tool Status

`collapsed-status` · Displays a single activity word in `StatusLabel` (`Thinking`, `Clicking`, `Typing`, `Looking`, `Waiting`) while a `Turn` runs with the panel collapsed.

## Expanded states (`460 × 520 px`)

### Expanded Chat

`expanded-chat` · Main `ChatPanel` showing `NotchHeader`, scrollable `ChatTranscript`, and `ChatInputBar` with live status inside the input placeholder.

### Expanded Guarded Action Approval

`expanded-approval` · Same `ChatPanel` layout with `ApprovalBar` revealed inline showing **Approve** and **Cancel** buttons for `write_file` or `run_command` confirmation.

### Expanded Settings

`expanded-settings` · Stacked `SettingsPanel` allowing provider selection (`Groq`, `OpenRouter`, `Gemini API`) and model selection via `EditableModelComboBox`.
