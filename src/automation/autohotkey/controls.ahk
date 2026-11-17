#Requires AutoHotkey v2.0

; Clicks at a specific coordinate and waits briefly
ClickAt(x, y) {
    Click(x, y)
    Sleep(500)
}

; Toggles Windows Voice Typing (Win + H)
ToggleVoiceTyping() {
    Send("#h")
    Sleep(500)
}

; Sends a keyboard shortcut
SendShortcut(shortcut) {
    Send(shortcut)
    Sleep(500)
}

; Shows a tooltip message
ShowMessage(msg) {
    CoordMode("ToolTip", "Screen")
    ToolTip(msg, 0, A_ScreenHeight)
    Sleep(500)
}

; Clears the tooltip
ClearMessage() {
    ToolTip()
    Sleep(500)
}

; Copies the given data to the clipboard
CopyToClipboard(data) {
    if (data = "")
        return
    A_Clipboard := ""
    A_Clipboard := data
    ClipWait(2)
    Sleep(500)
}

; Pastes the current clipboard content
Paste() {
    Send("^v")
    Sleep(500)
}

; Brings the target application to the foreground, launching it if necessary
FocusApp() {
    global TargetApp, TargetExec
    if !WinActive(TargetApp) {
        if !WinExist(TargetApp) {
            if (TargetExec = "") {
                ShowMessage("Error: No _Exec path defined for: " TargetApp)
                SetTimer(ClearMessage, -3000)
                return false
            }
            try {
                Run(TargetExec)
            } catch {
                ShowMessage("Error: Could not launch " TargetExec)
                SetTimer(ClearMessage, -3000)
                return false
            }
            if !WinWait(TargetApp, , 10) {
                ShowMessage("Error: Application did not start in time.")
                Sleep(3000)
                ClearMessage()
                return false
            }
            WinActivate(TargetApp)
        } else {
            if (WinGetMinMax(TargetApp) = -1) {
                WinRestore(TargetApp)
            }
            WinActivate(TargetApp)
        }
        if !WinWaitActive(TargetApp, , 2) {
            ShowMessage("Error: Could not activate target application.")
            Sleep(3000)
            ClearMessage()
            return false
        }
    }
    Sleep(500)
    return true
}

ClearTextField() {
    oldClip := A_Clipboard
    A_Clipboard := ""
    Send("^a^c")

    if (ClipWait(0.5) && Trim(A_Clipboard) != "") {
        Send("{Backspace}")
        Sleep(500)
    } else {
        Send("{Right}")
    }

    A_Clipboard := oldClip
    Sleep(500)
}

; Types literal text
TypeText(text) {
    SendText(text)
    Sleep(500)
}

; ── OCR Perception Primitives ──────────────────────────────────────────────────

; Helper to resolve target window and calculate cropping options
_GetOcrTargetAndOptions(region := "") {
    global TargetApp
    targetWin := ""
    if (TargetApp != "" && WinExist(TargetApp)) {
        targetWin := TargetApp
    } else if (WinExist("A")) {
        targetWin := "A"
    }

    opts := {}

    if (targetWin != "" && region != "") {
        normRegion := Trim(region)
        if (normRegion = "chat_panel") {
            normRegion := "right:35%"
        }

        ; Directional percentage (e.g. right:35%, left:30%, top:25%, bottom:50%)
        if (RegExMatch(normRegion, "i)^(right|left|top|bottom)\s*[:=_-]?\s*(\d+(?:\.\d+)?)%?$", &m)) {
            try {
                WinGetClientPos(&cx, &cy, &cw, &ch, targetWin)
                side := StrLower(m[1])
                pct := Float(m[2])
                if (pct > 1.0)
                    pct := pct / 100.0
                pct := Max(0.01, Min(1.0, pct))

                if (side = "right") {
                    w := Max(10, Round(cw * pct))
                    opts := { x: Max(0, cw - w), y: 0, w: w, h: ch }
                } else if (side = "left") {
                    w := Max(10, Round(cw * pct))
                    opts := { x: 0, y: 0, w: w, h: ch }
                } else if (side = "top") {
                    h := Max(10, Round(ch * pct))
                    opts := { x: 0, y: 0, w: cw, h: h }
                } else if (side = "bottom") {
                    h := Max(10, Round(ch * pct))
                    opts := { x: 0, y: Max(0, ch - h), w: cw, h: h }
                }
            } catch {
                opts := {}
            }
        }
        ; Coordinate rectangle [x, y, w, h]
        else if (RegExMatch(normRegion, "^\s*\[?\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\]?\s*$", &m)) {
            opts := { x: Integer(m[1]), y: Integer(m[2]), w: Integer(m[3]), h: Integer(m[4]) }
        }
    }

    return { targetWin: targetWin, opts: opts }
}

; Extracts recognized text from the target application window (or specified region)
ReadWindowText(region := "") {
    info := _GetOcrTargetAndOptions(region)
    try {
        if (info.targetWin != "") {
            result := OCR.FromWindow(info.targetWin, info.opts)
        } else {
            result := OCR.FromDesktop(info.opts)
        }
        return Trim(result.Text)
    } catch as err {
        try {
            result := OCR.FromDesktop(info.opts)
            return Trim(result.Text)
        } catch as dErr {
            throw Error("OCR capture failed: " err.Message)
        }
    }
}

; Waits until the expected text appears in the window/region or timeout occurs
WaitForText(text, timeoutSec := 60, region := "") {
    sec := Integer(timeoutSec)
    if (sec <= 0)
        sec := 60

    info := _GetOcrTargetAndOptions(region)
    startTime := A_TickCount
    timeoutMs := sec * 1000
    needle := text

    ShowMessage("Notch: Waiting for '" needle "'...")

    loop {
        try {
            if (info.targetWin != "" && WinExist(info.targetWin)) {
                result := OCR.FromWindow(info.targetWin, info.opts)
            } else {
                result := OCR.FromDesktop(info.opts)
            }

            if (InStr(result.Text, needle, false)) {
                ClearMessage()
                return 1
            }
        } catch {
            ; Window might be temporarily resizing or switching
        }

        elapsedMs := A_TickCount - startTime
        if (elapsedMs >= timeoutMs) {
            ClearMessage()
            throw Error("Timeout waiting for '" needle "' after " sec "s")
        }

        remainingSec := Ceil((timeoutMs - elapsedMs) / 1000)
        ShowMessage("Notch: Waiting for '" needle "' (" remainingSec "s remaining)...")
        Sleep(500)
    }
}
