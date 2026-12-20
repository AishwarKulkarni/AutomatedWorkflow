"""Saved Workflow templates with {{field}} placeholders and atomic persistence."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.config import atomic_write_json, default_data_dir
from core.shortcuts import CLEAR_MARKS, CURSOR_CLICKS, LocalCommands, normalize_phrase

FIELD_PATTERN = re.compile(r"\{\{\s*([a-z][a-z0-9_]{0,31})\s*\}\}")
WORKFLOW_NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9 _-]{0,47}$", re.IGNORECASE)
MAX_WORKFLOW_STEPS = 8

_SENSITIVE_STEP_RE = re.compile(
    r"\b(?:click|press|delete|remove|pay|buy|send|submit|run|execute|type)\b",
    re.IGNORECASE,
)


def extract_placeholders(steps: list[str]) -> list[str]:
    found: list[str] = []
    for step in steps:
        for match in FIELD_PATTERN.finditer(step):
            name = match.group(1)
            if name not in found:
                found.append(name)
    return found


def is_sensitive_step(step: str) -> bool:
    """Sensitive workflow steps always prompt for approval, even under Never."""
    return bool(_SENSITIVE_STEP_RE.search(step or ""))


class WorkflowValidationError(ValueError):
    def __init__(self, index: int, message: str):
        super().__init__(f"Step {index}: {message}")
        self.index = index


def validate_workflow(steps: list[str]) -> None:
    if not isinstance(steps, (list, tuple)) or not 1 <= len(steps) <= MAX_WORKFLOW_STEPS:
        raise WorkflowValidationError(1, "Expected 1–8 local commands.")
    parser = LocalCommands()
    for index, line in enumerate(steps, 1):
        try:
            if not isinstance(line, str) or not line.strip() or len(line) > 5000:
                raise ValueError("Expected a command of 1–5000 characters.")
            sample = FIELD_PATTERN.sub("sample", line)
            if sample != line and not re.match(r"^(type|click|expect|wait for|label|open)\s", line, re.I):
                raise ValueError("Fields must belong to a command argument.")
            if "{" in sample or "}" in sample:
                raise ValueError("Invalid placeholder.")
            if (normalize_phrase(sample) in CLEAR_MARKS | CURSOR_CLICKS.keys()
                    or re.fullmatch(r"(click|expect|wait for)\s+.{1,96}", sample, re.I)
                    or parser.match_number_command(sample) or parser.match_point_command(sample)
                    or parser.match(sample)):
                continue
            raise ValueError("Unsupported local command.")
        except ValueError as exc:
            raise WorkflowValidationError(index, str(exc)) from exc


def render_workflow_steps(steps: list[str], values: dict[str, str]) -> list[str]:
    """Fill {{field}} placeholders safely (rejects missing fields)."""
    validate_workflow(steps)
    required = extract_placeholders(steps)
    missing = [f for f in required if not str(values.get(f, "")).strip()]
    if missing:
        raise ValueError(f"Missing workflow field(s): {', '.join(missing)}")

    def _sub(match: re.Match[str]) -> str:
        return str(values[match.group(1)]).strip()

    rendered = []
    for index, step in enumerate(steps, 1):
        line = FIELD_PATTERN.sub(_sub, step)
        if line != step and step.lower().startswith("open "):
            actions = LocalCommands().match(line)
            if not actions or actions[0].action != "open":
                raise ValueError(f"Step {index}: expected an application or folder name.")
        if line != step and step.lower().startswith("click ") and LocalCommands().match_number_command(line):
            raise ValueError(f"Step {index}: expected a named control.")
        rendered.append(line)
    return rendered


@dataclass(frozen=True)
class WorkflowTemplate:
    name: str
    steps: tuple[str, ...]

    @property
    def placeholders(self) -> list[str]:
        return extract_placeholders(list(self.steps))

    @property
    def has_sensitive_steps(self) -> bool:
        return any(is_sensitive_step(s) for s in self.steps)


class WorkflowStore:
    """Atomic workflows.json store enforcing voice read/run-only safety."""

    def __init__(self, data_dir: Path | None = None) -> None:
        base = Path(data_dir) if data_dir is not None else default_data_dir()
        self.path = base / "workflows.json"

    def load_all(self) -> dict[str, WorkflowTemplate]:
        if not self.path.exists():
            return {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            return {}
        if not isinstance(raw, dict):
            return {}
        out: dict[str, WorkflowTemplate] = {}
        for name, steps in raw.items():
            if isinstance(name, str) and isinstance(steps, list) and 1 <= len(steps) <= MAX_WORKFLOW_STEPS:
                clean_steps = tuple(str(s).strip() for s in steps if str(s).strip())
                if clean_steps:
                    out[name] = WorkflowTemplate(name=name, steps=clean_steps)
        return out

    def save(self, name: str, steps: list[str], *, source: str = "ui") -> WorkflowTemplate:
        if source == "voice":
            raise PermissionError("Voice cannot save or edit workflows. Use the Workflows tab.")
        cleaned_name = " ".join((name or "").strip().split())
        if not WORKFLOW_NAME_PATTERN.match(cleaned_name):
            raise ValueError("Workflow name must be 1–48 letters, numbers, spaces, hyphens, or underscores.")
        if not isinstance(steps, list) or not all(isinstance(s, str) for s in steps):
            raise ValueError("Expected a list of local command strings.")
        clean_steps = [s.strip() for s in steps if s.strip()]
        if not (1 <= len(clean_steps) <= MAX_WORKFLOW_STEPS):
            raise ValueError(f"Workflow must have 1–{MAX_WORKFLOW_STEPS} steps.")

        all_wf = self.load_all()
        validate_workflow(clean_steps)
        wf = WorkflowTemplate(name=cleaned_name, steps=tuple(clean_steps))
        all_wf[cleaned_name] = wf
        atomic_write_json(self.path, {k: list(v.steps) for k, v in all_wf.items()})
        return wf

    def delete(self, name: str, *, source: str = "ui") -> bool:
        if source == "voice":
            raise PermissionError("Voice cannot delete workflows. Use the Workflows tab.")
        all_wf = self.load_all()
        if name not in all_wf:
            return False
        del all_wf[name]
        atomic_write_json(self.path, {k: list(v.steps) for k, v in all_wf.items()})
        return True
