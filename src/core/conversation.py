"""Bounded history and conservative desktop intent recognition."""
import re

_ACTION = re.compile(
    r"\b(?:click|press|select|open|close|launch|switch|scroll|type|copy|paste|"
    r"move|drag|search|show|point|read|send|save|delete|run|play|"
    r"bring up|navigate to|go to|look up|find|do it|do that|try again)\b", re.I)
_SCREEN_CONTEXT = re.compile(
    r"\b(?:my|this|current|active|visible)\s+(?:screen|screenshot|display|window|tab|page|"
    r"document|image|button|dialog|menu|field|panel|cursor|icon)\b|"
    r"\b(?:on|from)\s+(?:(?:my|the|this)\s+)?(?:screen|display|window|tab|page)\b|"
    r"\b(?:what do you see|can you see|could you see|what is visible)\b", re.I)
_INFORMATIONAL = re.compile(
    r"^(?:what|why|how|when|where|who|explain|describe|tell me|teach me|"
    r"summarize|compare|brainstorm|write|draft|translate|is it|are there|"
    r"can you (?:explain|tell me|describe|summarize|compare|write|draft|translate))\b", re.I)
_FOLLOWED_ACTION = re.compile(
    r"\b(?:and|then)\s+(?:please\s+)?(?:click|press|select|open|close|launch|"
    r"switch|scroll|type|copy|paste|move|drag|search|show|point|read|send|"
    r"save|delete|run|play)\b", re.I)
_STATEMENT = re.compile(r"^(?:i|we|they|he|she|it)\b", re.I)
_PERSONAL_REQUEST = re.compile(r"^i\s+(?:want|need|would like)\s+you\s+to\b", re.I)


def bounded_history(messages):
    result = []
    budget = 16000
    for message in reversed(messages[-20:]):
        if message.get("role") not in ("user", "assistant") or not isinstance(message.get("content"), str):
            continue
        text = message["content"][-min(4000, budget):]
        if text:
            result.append({"role": message["role"], "content": text})
            budget -= len(text)
        if budget <= 0:
            break
    return list(reversed(result))


def conversation_only(prompt, history):
    """Keep ordinary conversation off the desktop unless current-screen context or action is asked for."""
    clean = prompt.strip()
    if _SCREEN_CONTEXT.search(clean):
        return False
    if _FOLLOWED_ACTION.search(clean):
        return False
    if _INFORMATIONAL.search(clean):
        return True
    if _STATEMENT.search(clean) and not _PERSONAL_REQUEST.search(clean):
        return True
    return not bool(_ACTION.search(clean))
