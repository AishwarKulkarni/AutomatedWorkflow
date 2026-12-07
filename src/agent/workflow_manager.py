import logging
import os
import re

from config import INSTRUCTIONS_DIR as _DEFAULT_INSTRUCTIONS_DIR

logger = logging.getLogger(__name__)

INSTRUCTIONS_DIR = _DEFAULT_INSTRUCTIONS_DIR


def _parse_frontmatter(content: str) -> tuple[dict, str]:
    """Extracts simple key-value YAML frontmatter and body."""
    metadata: dict[str, str] = {}
    body = content
    match = re.match(r"^\s*---\r?\n([\s\S]*?)\r?\n---\r?\n?([\s\S]*)$", content)
    if match:
        fm_text = match.group(1)
        body = match.group(2).strip()
        for line in fm_text.splitlines():
            stripped = line.strip()
            if stripped and ":" in stripped and not stripped.startswith("#"):
                k, v = stripped.split(":", 1)
                metadata[k.strip().lower()] = v.strip().strip("'\"")
    return metadata, body


def scan_workflows() -> dict[str, dict]:
    """
    Scans the instructions/ directory and returns metadata for all .md files.
    Tolerates formatting errors without raising exceptions.
    """
    workflows: dict[str, dict] = {}
    if not os.path.exists(INSTRUCTIONS_DIR):
        try:
            os.makedirs(INSTRUCTIONS_DIR, exist_ok=True)
        except OSError as e:
            logger.warning("Could not create instructions directory: %s", e)
            return workflows

    for filename in sorted(os.listdir(INSTRUCTIONS_DIR)):
        if not filename.endswith(".md"):
            continue

        file_path = os.path.join(INSTRUCTIONS_DIR, filename)
        stem = os.path.splitext(filename)[0]

        try:
            with open(file_path, "r", encoding="utf-8") as f:
                content = f.read()

            metadata, body = _parse_frontmatter(content)
            name = metadata.get("name", stem).strip()
            description = metadata.get("description", "").strip()

            if not description:
                for line in body.splitlines():
                    cleaned = line.strip()
                    if cleaned and not cleaned.startswith("#") and not cleaned.startswith("-"):
                        description = cleaned
                        break
                if not description:
                    description = f"App instructions for {name}"

            workflows[name.lower()] = {
                "name": name,
                "stem": stem.lower(),
                "file_path": file_path,
                "description": description,
                "content": content,
            }
        except Exception as e:
            logger.warning("Failed to parse workflow file %s: %s", filename, e)

    return workflows


def get_workflow_catalog_prompt() -> str:
    """Generates the Available Workflows block for the LLM system prompt."""
    workflows = scan_workflows()
    if not workflows:
        return (
            "## Available Workflows\n"
            "Currently no workflows are defined in the instructions/ directory. "
            "You cannot perform desktop automation actions until a workflow is created.\n\n"
        )

    catalog = [
        "## Available Workflows\n",
        "You are allowed to execute desktop automation ONLY if the user request matches one of these workflows:\n",
    ]
    for wf in workflows.values():
        catalog.append(f"- **{wf['name']}**: {wf['description']}\n")
    catalog.append("\n")
    return "".join(catalog)


def read_workflow(workflow_name: str) -> dict:
    """Reads and returns the workflow markdown content."""
    workflows = scan_workflows()
    key = workflow_name.strip().lower()
    if key.endswith(".md"):
        key = key[:-3]

    matched = workflows.get(key)
    if not matched:
        for wf in workflows.values():
            if wf.get("stem") == key:
                matched = wf
                break

    if not matched and key:
        partial_matches = [
            wf for k, wf in workflows.items()
            if key in k or k in key or key in wf.get("stem", "")
        ]
        if len(partial_matches) == 1:
            matched = partial_matches[0]
        elif len(partial_matches) > 1:
            names = ", ".join(wf["name"] for wf in partial_matches)
            return {
                "success": False,
                "error": f"Workflow '{workflow_name}' is ambiguous. Matching workflows: {names}",
            }

    if not matched:
        available = ", ".join(workflows.keys()) if workflows else "None"
        return {
            "success": False,
            "error": f"Workflow '{workflow_name}' not found. Available workflows: {available}",
        }

    return {
        "success": True,
        "workflow_name": matched["name"],
        "content": matched["content"],
    }
