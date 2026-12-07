#Requires AutoHotkey v2.0
#Include controls.ahk
#Include apps.ahk
#Include libraries/JSON.ahk
#Include libraries/OCR.ahk

; ─────────────────────────────────────────────────────────────────────────────
; agent_runner.ahk — Persistent stdin/stdout JSON command loop.
;
; Python sends one JSON command per line on stdin:
;   { "action": "TypeText", "args": ["Hello"], "target_app": "App_Notepad" }
;
; AHK writes one JSON result per line to stdout:
;   { "success": true, "output": "", "error": "", "duration_ms": 42 }
;
; The process stays alive for the whole session; Python restarts it on crash.
; ─────────────────────────────────────────────────────────────────────────────

SetWorkingDir(A_InitialWorkingDir)

; Persistent globals used by control functions that reference TargetApp/TargetExec
global TargetApp := ""
global TargetExec := ""

; Explicit allowlist of actions callable from Python IPC
global AllowedActions := Map(
    "FocusApp", FocusApp,
    "TypeText", TypeText,
    "CopyToClipboard", CopyToClipboard,
    "Paste", Paste,
    "ClickAt", ClickAt,
    "SendShortcut", SendShortcut,
    "ShowMessage", ShowMessage,
    "ClearMessage", ClearMessage,
    "ClearTextField", ClearTextField,
    "ToggleVoiceTyping", ToggleVoiceTyping,
    "ReadWindowText", ReadWindowText,
    "WaitForText", WaitForText
)

; Open stdin for reading and stdout for writing (UTF-8)
stdin := FileOpen("*", "r", "UTF-8")
stdout := FileOpen("*", "w", "UTF-8")

if (!IsObject(stdin) || !IsObject(stdout)) {
    ExitApp(1)
}

; ── Main loop ────────────────────────────────────────────────────────────────
loop {
    ; ReadLine blocks until a complete \n-terminated line arrives.
    ; Returns "" on EOF (pipe closed by Python → orderly shutdown).
    line := stdin.ReadLine()
    if (line = "") {
        break   ; EOF — exit cleanly
    }

    line := Trim(line, " `t`r`n")
    if (line = "") {
        continue
    }

    ; ── Parse command ────────────────────────────────────────────────────────
    startMs := A_TickCount
    cmd := ""
    try {
        cmd := JSON.parse(line)
    } catch as parseErr {
        _WriteResult(stdout, false, "", "JSON parse error: " parseErr.Message, A_TickCount - startMs)
        continue
    }

    ; ── Resolve target_app / target_win / target_exec ────────────────────────
    TargetApp := ""
    TargetExec := ""

    if (cmd.Has("target_win") && cmd["target_win"] != "") {
        TargetApp := cmd["target_win"]
    } else if (cmd.Has("target_app") && cmd["target_app"] != "") {
        rawTarget := String(cmd["target_app"])
        lowerTarget := StrLower(Trim(rawTarget))
        if (lowerTarget = "a" || lowerTarget = "active" || lowerTarget = "foreground") {
            TargetApp := "A"
        } else if (RegExMatch(rawTarget, "^[A-Za-z_][A-Za-z0-9_]*$")) {
            try {
                if IsSet(%rawTarget%) {
                    TargetApp := %rawTarget%
                } else {
                    TargetApp := rawTarget
                }
                execVar := rawTarget "_Exec"
                if IsSet(%execVar%) {
                    TargetExec := %execVar%
                }
            } catch {
                TargetApp := rawTarget
            }
        } else {
            TargetApp := rawTarget
        }
    }

    if (cmd.Has("target_exec") && cmd["target_exec"] != "") {
        TargetExec := cmd["target_exec"]
    }

    ; ── Dispatch action ──────────────────────────────────────────────────────
    if (!cmd.Has("action") || cmd["action"] = "") {
        _WriteResult(stdout, false, "", "Missing 'action' field in command", A_TickCount - startMs)
        continue
    }

    actionName := String(cmd["action"])
    args := cmd.Has("args") && IsObject(cmd["args"]) ? cmd["args"] : []

    if (!AllowedActions.Has(actionName)) {
        _WriteResult(stdout, false, "", "Unknown action: " actionName, A_TickCount - startMs)
        continue
    }

    fn := AllowedActions[actionName]
    output := ""
    try {
        retVal := fn(args*)
        if (actionName = "FocusApp" && !retVal) {
            _WriteResult(stdout, false, "", "FocusApp failed for target: " TargetApp, A_TickCount - startMs)
            continue
        }
        if (retVal != "" && retVal != 0 && retVal != false) {
            output := String(retVal)
        }
        _WriteResult(stdout, true, output, "", A_TickCount - startMs)
    } catch as execErr {
        _WriteResult(stdout, false, "", "Error in " actionName ": " execErr.Message, A_TickCount - startMs)
    }
}

ExitApp(0)

; ── Helper: serialise and flush a result line to stdout ──────────────────────
_WriteResult(fileObj, success, output, error, duration_ms) {
    result := Map(
        "success", success ? JSON.true : JSON.false,
        "output", output,
        "error", error,
        "duration_ms", duration_ms
    )
    fileObj.WriteLine(JSON.stringify(result, 0))
    fileObj.Read(0)   ; flush — forces buffered data to reach Python immediately
}
