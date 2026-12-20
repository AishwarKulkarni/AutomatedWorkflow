"""Bounded text context and explicit conversation follow-up recognition."""
import re

_FOLLOWUP = re.compile(
    r"^(?:(?:can you )?(?:repeat|rephrase|explain|summarize) (?:that answer|your (?:last |previous )?(?:answer|reply)|our conversation)"
    r"|what (?:did (?:i|you|we) (?:just )?(?:say|ask|choose|mention|recommend|decide)"
    r"|(?:was|were) (?:my|your|our) (?:last|previous|first) (?:answer|question|message))"
    r"|what were we (?:talking about|discussing)"
    r"|(?:actually[, ]+)?i meant)\b", re.I)
_VISUAL_OR_ACTION = re.compile(
    r"\b(?:screen|screenshot|display|visible|selected|highlighted|window|tab|page|link|button|dialog|menu|field|"
    r"panel|cursor|icon|document|image|click|press|select|open|close|launch|switch|scroll|type|copy|paste|"
    r"move|drag|search|show|point|read|send|save|delete|run|play|do it|do that|try again)\b", re.I)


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
    return bool(history and _FOLLOWUP.search(prompt.strip()) and not _VISUAL_OR_ACTION.search(prompt))
