#Requires AutoHotkey v2.0

; ─────────────────────────────────────────────────────────────────────────────
; apps.ahk — Application target definitions and dynamic executable resolution.
;
; Defines window match titles (App_<Name>) and dynamically resolved launch paths
; (App_<Name>_Exec) using environment variables (%LOCALAPPDATA%, %ProgramFiles%, etc.).
; ─────────────────────────────────────────────────────────────────────────────

_FirstExistingPath(paths) {
    for p in paths {
        if (p != "" && FileExist(p))
            return p
    }
    return ""
}

ResolveAntigravityIDEPath() {
    localAppData := EnvGet("LOCALAPPDATA")
    progFiles := EnvGet("ProgramFiles")
    progFiles86 := EnvGet("ProgramFiles(x86)")
    candidates := [
        localAppData "\Programs\Antigravity IDE\Antigravity IDE.exe",
        progFiles "\Antigravity IDE\Antigravity IDE.exe",
        progFiles86 "\Antigravity IDE\Antigravity IDE.exe"
    ]
    found := _FirstExistingPath(candidates)
    return (found != "") ? found : "Antigravity IDE.exe"
}

ResolveAntigravityAppPath() {
    localAppData := EnvGet("LOCALAPPDATA")
    progFiles := EnvGet("ProgramFiles")
    progFiles86 := EnvGet("ProgramFiles(x86)")
    candidates := [
        localAppData "\Programs\antigravity\Antigravity.exe",
        progFiles "\antigravity\Antigravity.exe",
        progFiles86 "\antigravity\Antigravity.exe"
    ]
    found := _FirstExistingPath(candidates)
    return (found != "") ? found : "Antigravity.exe"
}

ResolveNotepadPath() {
    winDir := EnvGet("SystemRoot")
    if (winDir = "")
        winDir := EnvGet("WINDIR")
    if (winDir = "")
        winDir := "C:\Windows"
    candidates := [
        winDir "\System32\notepad.exe",
        winDir "\notepad.exe"
    ]
    found := _FirstExistingPath(candidates)
    return (found != "") ? found : "notepad.exe"
}

ResolveBravePath() {
    localAppData := EnvGet("LOCALAPPDATA")
    progFiles := EnvGet("ProgramFiles")
    progFiles86 := EnvGet("ProgramFiles(x86)")
    candidates := [
        progFiles "\BraveSoftware\Brave-Browser\Application\brave.exe",
        progFiles86 "\BraveSoftware\Brave-Browser\Application\brave.exe",
        localAppData "\BraveSoftware\Brave-Browser\Application\brave.exe"
    ]
    found := _FirstExistingPath(candidates)
    return (found != "") ? found : "brave.exe"
}

ResolveChatGPTPath() {
    localAppData := EnvGet("LOCALAPPDATA")
    progFiles := EnvGet("ProgramFiles")
    candidates := [
        localAppData "\Programs\ChatGPT\ChatGPT.exe",
        progFiles "\ChatGPT\ChatGPT.exe"
    ]
    found := _FirstExistingPath(candidates)
    if (found != "")
        return found

    ; Default to UWP AppsFolder
    return "explorer.exe shell:AppsFolder\OpenAI.Codex_2p2nqsd0c76g0!App"
}

Global App_Antigravity := "ahk_exe Antigravity IDE.exe"
Global App_Antigravity_Exec := ResolveAntigravityIDEPath()

Global App_AntigravityApp := "ahk_exe Antigravity.exe"
Global App_AntigravityApp_Exec := ResolveAntigravityAppPath()

Global App_Notepad := "ahk_exe Notepad.exe"
Global App_Notepad_Exec := ResolveNotepadPath()

Global App_Brave := "ahk_exe brave.exe"
Global App_Brave_Exec := ResolveBravePath()

Global App_ChatGPT := "ChatGPT"
Global App_ChatGPT_Exec := ResolveChatGPTPath()
