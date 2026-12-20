"""Verified fixed-path Windows application catalog."""
import os
from pathlib import Path

APPLICATIONS = {
    "chrome": ("Google/Chrome/Application/chrome.exe",),
    "google chrome": ("Google/Chrome/Application/chrome.exe",),
    "edge": ("Microsoft/Edge/Application/msedge.exe",),
    "microsoft edge": ("Microsoft/Edge/Application/msedge.exe",),
    "firefox": ("Mozilla Firefox/firefox.exe",),
    "brave": ("BraveSoftware/Brave-Browser/Application/brave.exe",),
    "vs code": ("Microsoft VS Code/Code.exe", "Programs/Microsoft VS Code/Code.exe"),
    "visual studio code": ("Microsoft VS Code/Code.exe", "Programs/Microsoft VS Code/Code.exe"),
    "code": ("Microsoft VS Code/Code.exe", "Programs/Microsoft VS Code/Code.exe"),
    "word": ("Microsoft Office/root/Office16/WINWORD.EXE", "Microsoft Office/Office16/WINWORD.EXE"),
    "excel": ("Microsoft Office/root/Office16/EXCEL.EXE", "Microsoft Office/Office16/EXCEL.EXE"),
    "powerpoint": ("Microsoft Office/root/Office16/POWERPNT.EXE", "Microsoft Office/Office16/POWERPNT.EXE"),
    "outlook": ("Microsoft Office/root/Office16/OUTLOOK.EXE", "Microsoft Office/Office16/OUTLOOK.EXE"),
    "slack": ("slack/slack.exe",),

}


def resolve_application(name):
    paths = APPLICATIONS.get(name)
    if paths is None:
        return None
    for variable in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        value = os.environ.get(variable)
        if not value:
            continue
        root = Path(value).resolve()
        for relative in paths:
            candidate = root / relative
            resolved = candidate.resolve()
            try:
                resolved.relative_to(root)
            except ValueError:
                continue
            if resolved.is_file():
                return ("exe", [str(resolved)])
    return ("exe_name", [name])
