"""Local risk classifier with strict priority and model-effect escalation-only rule."""

from __future__ import annotations

import re

from core.commands import ActionStep

# Highest risk first
RISK_PRIORITY: tuple[str, ...] = (
    "pay",
    "delete",
    "run",
    "send",
    "record",
    "move",
    "agree",
    "unknown",
    "navigate",
    "none",
)

_RISK_RANK: dict[str, int] = {name: idx for idx, name in enumerate(RISK_PRIORITY)}

HAND_ONLY_RISKS = frozenset({"pay", "delete", "run", "unknown"})

_TERMINAL_EXES = frozenset({
    "cmd.exe",
    "powershell.exe",
    "pwsh.exe",
    "windowsterminal.exe",
    "wt.exe",
    "bash.exe",
    "wsl.exe",
    "git-bash.exe",
})

_CHAT_EXES = frozenset({
    "discord.exe",
    "slack.exe",
    "teams.exe",
    "ms-teams.exe",
    "whatsapp.exe",
    "telegram.exe",
    "signal.exe",
    "outlook.exe",
    "thunderbird.exe",
})

_LABEL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("pay", re.compile(r"\b(?:pay|purchase|buy\s+now|checkout|place\s+order|transfer|subscribe|confirm\s+payment|donate|charge)\b", re.I)),
    ("delete", re.compile(r"\b(?:delete|remove|erase|trash|uninstall|wipe|format|destroy|clear\s+all|discard\s+permanently|empty\s+bin)\b", re.I)),
    ("run", re.compile(r"\b(?:run|execute|install|deploy|publish|commit|push|grant|allow\s+access|reset|restart|shut\s*down|sign\s+out)\b", re.I)),
    ("send", re.compile(r"\b(?:send|submit|post|reply|tweet|publish|share|email|message|forward)\b", re.I)),
    ("move", re.compile(r"\b(?:move|rename|overwrite|replace|save\s+as)\b", re.I)),
    ("agree", re.compile(r"\b(?:agree|accept|confirm|approve|authorize|consent|yes|ok)\b", re.I)),
)


def escalate_risk(base: str, proposed: str) -> str:
    """Return the HIGHER risk between local classification and model step.effect."""
    b = base if base in _RISK_RANK else "unknown"
    p = proposed if proposed in _RISK_RANK else "unknown"
    # Model effects cannot downgrade local risk; treat unknown/read carefully.
    return b if _RISK_RANK[b] <= _RISK_RANK[p] else p


def _effect_to_risk(effect: str) -> str:
    if effect in ("pay", "delete", "run", "send", "record", "move", "agree", "unknown"):
        return effect
    if effect in ("navigate", "read", "none"):
        return "none"
    if effect == "edit":
        return "move"
    return "unknown"


def classify_risk(
    step: ActionStep,
    *,
    target_label: str = "",
    exe_name: str = "",
    is_numbered_control: bool = False,
) -> str:
    """Classify local risk for an ActionStep. Model step.effect can ONLY add risk."""
    exe = (exe_name or "").lower()
    label = (target_label or "").strip()

    if step.action == "record":
        local = "record"
    elif step.action in ("open", "scroll", "move", "wait", "label", "box", "line"):
        local = "none"
    elif step.action == "copy_region":
        local = "move"
    elif step.action == "type":
        local = "run" if exe in _TERMINAL_EXES else "move"
    elif step.action == "press":
        if step.key == "enter":
            if exe in _TERMINAL_EXES:
                local = "run"
            elif exe in _CHAT_EXES:
                local = "send"
            else:
                local = "unknown"
        elif step.key == "delete" or (step.key == "d" and "shift" in step.modifiers):
            local = "delete"
        elif step.key == "space":
            local = "unknown"
        elif _is_safe_nav_key(step):
            local = "none"
        else:
            local = "unknown"
    elif step.action in ("click", "double_click", "right_click"):
        if not label:
            local = "unknown"
        else:
            local = "unknown"
            for risk, pat in _LABEL_PATTERNS:
                if pat.search(label):
                    local = risk
                    break
            if local == "unknown" and is_numbered_control:
                local = "agree"
    else:
        local = "unknown"

    model_risk = _effect_to_risk(step.effect)
    return escalate_risk(local, model_risk)


def _is_safe_nav_key(step: ActionStep) -> bool:
    if not step.modifiers and step.key in ("up", "down", "left", "right", "pageup", "pagedown", "home", "end", "esc", "f5"):
        return True
    if step.modifiers == ("alt",) and step.key in ("left", "right"):
        return True
    return False


def needs_hand(risk: str, *, target_label: str = "") -> bool:
    """Voice can never approve pay, delete, run, unknown, or unnamed clicks."""
    if risk in HAND_ONLY_RISKS:
        return True
    if not (target_label or "").strip() and risk not in ("record", "send", "move", "agree", "navigate", "none"):
        return True
    return False
