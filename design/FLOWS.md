# User flows

End-to-end flows for Notch, including approval, cancellation, and error paths. State names match [SCREENS.md](SCREENS.md).

## 1. Launch and toggle

```mermaid
flowchart LR
  start["App launched (main.py)"] --> idle["collapsed-idle"]
  idle -- "Ctrl+Space" --> chat["expanded-chat"]
  chat -- "Escape or Ctrl+Space" --> idle
  chat -- "Settings button" --> settings["expanded-settings"]
  settings -- "Back button" --> chat
```

## 2. Typed Turn

| Step | User | Notch | State |
| --- | --- | --- | --- |
| 1 | Presses `Ctrl+Space` | Expands floating panel and focuses `ChatLineEdit` | `expanded-chat` |
| 2 | Types a request and presses Enter | Shows live status in input placeholder (e.g., `Thinking...`, `Looking at the screen...`) and starts `AgentManager` `Turn` | `expanded-chat` |
| 3 | Waits | Runs ReAct loop (up to 16 tool calls) | `collapsed-status` if collapsed |
| 4 | Receives reply | Appends plain-text reply to `ChatTranscript` and speaks it via `edge-tts` | `expanded-chat` |

## 3. Hands-free voice Turn

```mermaid
flowchart TD
  A["Press ` (backtick) or click MicButton"] --> B["collapsed-listening / active MicButton"]
  B --> C["sounddevice 16kHz -> AEC3 -> Silero VAD -> faster-whisper"]
  C --> D{"Local stop phrase?"}
  D -- "yes" --> E["Stop TTS / cancel Turn immediately"]
  D -- "no" --> F["Dispatch transcribed text to AgentManager"]
  F --> G["Speak reply via edge-tts (barge-in enabled)"]
  G --> B
```

Continuous listening stays active until toggled off or `VOICE_INACTIVITY_TIMEOUT` (`120s`) expires.

## 4. Guarded Action approval

```mermaid
flowchart TD
  A["Agent proposes write_file or run_command"] --> B["AgentManager pauses Turn"]
  B --> C["expanded-approval (ApprovalBar shown + confirmation spoken)"]
  C -- "Approve button or 'yes'" --> D["Execute tool and resume ReAct loop"]
  C -- "Cancel button or 'no'" --> E["Skip tool, inform model/user, resume or finish"]
```

## 5. Settings and provider switching

| Step | User | Notch | State |
| --- | --- | --- | --- |
| 1 | Clicks Settings icon in `NotchHeader` | Switches `QStackedWidget` to `SettingsPanel` | `expanded-settings` |
| 2 | Selects provider (`Groq`, `OpenRouter`, `Gemini API`) and model | Updates `QSettings` and active `AgentManager` provider config | `expanded-settings` |
| 3 | Clicks Back | Returns to `ChatPanel` without losing active transcript | `expanded-chat` |

## 6. Error and recovery

- **Network / HTTP 429 error:** `LLMClient` performs bounded retries before returning a structured error message displayed cleanly in chat without crashing Qt.
- **Automation / Win32 error:** `DesktopEngine` and `system_tools` return structured error dictionaries so the LLM can explain the issue or try another step.
- **Emergency stop (`Esc` × 2):** Pressing `Escape` twice within `1s` triggers `KillSwitch`, cancels the active turn, and releases any held Drive keys or mouse buttons.
- **TTS barge-in:** Speaking over Notch for at least `VOICE_BARGE_IN_MS` (`300ms`) interrupts playback automatically.
