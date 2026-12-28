# Components

Notch's UI follows Atomic Design under `src/ui/`. Every widget belongs to a single layer and reads shared colors, fonts, and dimensions from [src/ui/tokens.py](../src/ui/tokens.py) (mirrored in [tokens.json](tokens.json)).

| Tokens | Atoms | Molecules | Organisms | Templates & Coordinator |
| --- | --- | --- | --- | --- |
| [tokens.py](#tokens) | [buttons.py](#buttons) | [NotchHeader](#notchheader) | [ChatPanel](#chatpanel) | [NotchShell](#notchshell) |
| | [inputs.py](#inputs) | [ApprovalBar](#approvalbar) | [SettingsPanel](#settingspanel) | [Notch (`ui.py`)](#notch-coordinator) |
| | [labels.py](#labels) | [ChatInputBar](#chatinputbar) | | |
| | [wave_widget.py](#wavewidget) | [ChatTranscript](#chattranscript) | | |

## Tokens

`src/ui/tokens.py` · pure constants, QSS builders, and text helpers (no Qt widgets).

| Export | Purpose |
| --- | --- |
| `BG`, `BORDER`, `TEXT`, `MUTED`, `ACCENT`, `ERROR_COLOR`, `FONT` | Core palette and font stack |
| `COLLAPSED_IDLE_WIDTH`, `COLLAPSED_ACTIVE_WIDTH`, `COLLAPSED_HEIGHT`, `EXPANDED_SIZE`, `NOTCH_TOP_MARGIN` | Floating pill and expanded panel dimensions |
| `INPUT_PLACEHOLDER`, `STOP_PHRASES` | Default input prompt and local voice stop phrases |
| `collapsed_radius()`, `build_ptt_button_style()`, `build_panel_style()` | QSS builders |
| `strip_emojis()`, `is_stop_phrase()` | Pure UI text utilities |

## Atoms

Import boundary: **only `PyQt6` and `ui.tokens`**.

### Buttons
`src/ui/atoms/buttons.py`
- `IconButton` — compact icon action button (settings, back, collapse, new chat)
- `ActionButton` — primary/secondary action button (Approve, Cancel, Save)
- `MicButton` — hands-free microphone toggle styled via `build_ptt_button_style(active)`

### Inputs
`src/ui/atoms/inputs.py`
- `ChatLineEdit` — single-line user input whose placeholder displays live status when expanded
- `EditableModelComboBox` — editable dropdown for selecting or entering LLM model IDs

### Labels
`src/ui/atoms/labels.py`
- `BrandLabel` — Notch header brand text
- `StatusLabel` — single-word activity label shown in collapsed mode
- `ErrorLabel` — subtle inline error message
- `SectionTitleLabel` — section heading in `SettingsPanel`
- `HintLabel` — muted supporting hint text

### WaveWidget
`src/ui/atoms/wave_widget.py`
- Live animated audio waveform displayed inside the collapsed pill while listening or speaking.

## Molecules

Combine atoms into functional units. Communicate outward via `pyqtSignal` and pure methods.

### NotchHeader
`src/ui/molecules/notch_header.py`
- Top bar inside the expanded view with brand title, navigation/action buttons (New Chat, Settings/Back, Collapse).

### ApprovalBar
`src/ui/molecules/approval_bar.py`
- Inline **Approve / Cancel** controls displayed during a `Guarded Action` pause (`write_file`, `run_command`).

### ChatInputBar
`src/ui/molecules/chat_input_bar.py`
- Composes `ChatLineEdit`, `MicButton`, and live status placeholder updates.

### ChatTranscript
`src/ui/molecules/chat_transcript.py`
- Scrollable conversation history renderer (`render_transcript_html`) displaying user and assistant messages.

## Organisms

Complete feature panels composed from molecules and atoms. Must **not** directly instantiate or couple to `AgentManager`, `VoiceTranscriber`, `TTSManager`, or `HotkeyThread`.

### ChatPanel
`src/ui/organisms/chat_panel.py`
- Main expanded chat view combining `NotchHeader`, `ChatTranscript`, `ApprovalBar`, and `ChatInputBar`.

### SettingsPanel
`src/ui/organisms/settings_panel.py`
- Provider and model configuration panel (Groq, OpenRouter, Gemini API) using `EditableModelComboBox`, `SectionTitleLabel`, `HintLabel`, and `ActionButton`.

## Templates & Coordinator

### NotchShell
`src/ui/templates/notch_shell.py`
- Frameless, always-on-top dynamic-island window shell handling geometry, collapsed/expanded animations, focus, and `QStackedWidget` navigation between `ChatPanel` and `SettingsPanel`.

### Notch Coordinator
`src/ui/ui.py` (`Notch`)
- Thin coordinator subclassing `NotchShell` that wires UI signals to `AgentManager`, `VoiceTranscriber`, `TTSManager`, `HotkeyThread`, and `QSettings`.
