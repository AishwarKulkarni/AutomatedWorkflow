"""Normalized accessibility element tables & acting rules ported from Freefall (`uia.rs`, `privacy.rs`, `elements.py`).

Pure Python with no Win32 side effects so every rule (budget, offscreen narrowing,
password masking, dialog context, `Cf` normalization, `stale_target` ±1 px match,
and pattern-first `plan_act`) is fast and unit-testable on any OS.
"""

from __future__ import annotations

import time
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

from automation.win32 import TargetBinding

# UIA ControlType IDs
CTRL_BUTTON = 50000
CTRL_CHECK_BOX = 50002
CTRL_COMBO_BOX = 50003
CTRL_EDIT = 50004
CTRL_HYPERLINK = 50005
CTRL_IMAGE = 50006
CTRL_LIST_ITEM = 50007
CTRL_MENU_ITEM = 50011
CTRL_RADIO_BUTTON = 50013
CTRL_SLIDER = 50015
CTRL_SPINNER = 50016
CTRL_TAB_ITEM = 50019
CTRL_TEXT = 50020
CTRL_TREE_ITEM = 50024
CTRL_DATA_ITEM = 50029
CTRL_DOCUMENT = 50030
CTRL_SPLIT_BUTTON = 50031
CTRL_WINDOW = 50032

# UIA Property IDs cached in one TreeScope_Subtree request
PROP_BOUNDING_RECTANGLE = 30001
PROP_PROCESS_ID = 30002
PROP_CONTROL_TYPE = 30003
PROP_NAME = 30005
PROP_HAS_KEYBOARD_FOCUS = 30008
PROP_IS_ENABLED = 30010
PROP_AUTOMATION_ID = 30011
PROP_CLASS_NAME = 30012
PROP_HELP_TEXT = 30013
PROP_IS_PASSWORD = 30019
PROP_NATIVE_WINDOW_HANDLE = 30020
PROP_IS_OFFSCREEN = 30022
PROP_WINDOW_IS_MODAL = 30077
PROP_IS_DIALOG = 30174  # Windows 10 1809+; added individually

CACHED_PROPERTIES = (
    PROP_BOUNDING_RECTANGLE,
    PROP_PROCESS_ID,
    PROP_CONTROL_TYPE,
    PROP_NAME,
    PROP_HAS_KEYBOARD_FOCUS,
    PROP_IS_ENABLED,
    PROP_AUTOMATION_ID,
    PROP_HELP_TEXT,
    PROP_IS_PASSWORD,
    PROP_NATIVE_WINDOW_HANDLE,
    PROP_IS_OFFSCREEN,
)
DIALOG_PROPERTIES = (PROP_CLASS_NAME, PROP_WINDOW_IS_MODAL, PROP_IS_DIALOG)

DIALOG_CLASS = "#32770"
SECURE_ROLE = "password"
SECURE_BACKGROUND_FOCUS = (
    "background_focus: a password field is focused before typing, which would steal the foreground "
    "in Background mode; click it, then type"
)

MAX_NODES = 3000
MAX_SEEN = 60_000
MAX_DEPTH = 40
MAX_ELEMENTS = 150
MAX_VALUE_CHARS = 200
MAX_DIALOG_CHARS = 200
MAX_DIALOG_NODES = 80

CONTROLS = frozenset({
    "button", "field", "link", "tab", "menuitem", "cell", "row",
    "checkbox", "radio", "combobox", "slider", "document", "terminal",
})
CONTENT = frozenset({"text", "image"})
FIELD_ROLES = frozenset({"field", "combobox", "document"})

_ROLE_MAP = {
    CTRL_BUTTON: "button",
    CTRL_SPLIT_BUTTON: "button",
    CTRL_EDIT: "field",
    CTRL_DOCUMENT: "document",
    CTRL_HYPERLINK: "link",
    CTRL_TAB_ITEM: "tab",
    CTRL_MENU_ITEM: "menuitem",
    CTRL_DATA_ITEM: "cell",
    CTRL_LIST_ITEM: "row",
    CTRL_TREE_ITEM: "row",
    CTRL_CHECK_BOX: "checkbox",
    CTRL_RADIO_BUTTON: "radio",
    CTRL_COMBO_BOX: "combobox",
    CTRL_SLIDER: "slider",
    CTRL_SPINNER: "slider",
    CTRL_TEXT: "text",
    CTRL_IMAGE: "image",
    CTRL_WINDOW: "window",
}


def control_role(control_type: int) -> str:
    return _ROLE_MAP.get(int(control_type), "group")


def clean_text(value: str | None, limit: int = MAX_VALUE_CHARS) -> str | None:
    """Normalize to one printable line, dropping `Cf` format chars (e.g. zero-width spaces)."""
    if not value or not isinstance(value, str):
        return None
    if not value.isprintable():
        cleaned_chars = []
        for ch in value:
            if ch.isprintable():
                cleaned_chars.append(ch)
            elif unicodedata.category(ch) != "Cf":
                cleaned_chars.append(" ")
        value = "".join(cleaned_chars)
    collapsed = " ".join(value.split())
    return collapsed[:limit] if collapsed else None


def reads_value(control_type: int, is_password: bool, under_password: bool) -> bool:
    """Only plain Edit/ComboBox controls ever have ValuePattern.Value read."""
    return (not is_password) and (not under_password) and int(control_type) in (CTRL_EDIT, CTRL_COMBO_BOX)


def clip_value(value: str) -> str:
    return str(value)[:MAX_VALUE_CHARS]


@dataclass(frozen=True)
class Patterns:
    invoke: bool = False
    toggle: bool = False
    selection_item: bool = False
    expand_collapse: bool = False
    value: bool = False
    default_action: bool = False


@dataclass
class UiaBudget:
    kept: int = 0
    seen: int = 0

    @property
    def spent(self) -> bool:
        return self.kept >= MAX_NODES or self.seen >= MAX_SEEN


def shown_in_view(rect: tuple[int, int, int, int], view: tuple[int, int, int, int] | None) -> bool:
    """True when an element flagged offscreen still has a visible center inside `view`."""
    x, y, w, h = rect
    if w <= 1 or h <= 1:
        return False
    if view is None:
        return True
    vx, vy, vw, vh = view
    cx, cy = x + w // 2, y + h // 2
    return vx <= cx < vx + vw and vy <= cy < vy + vh


def narrow_view(
    view: tuple[int, int, int, int] | None,
    rect: tuple[int, int, int, int],
) -> tuple[int, int, int, int] | None:
    """Intersect current clip view with an in-view element's box (disjoint popups keep own rect)."""
    x, y, w, h = rect
    if w <= 0 or h <= 0:
        return view
    if view is None:
        return rect
    vx, vy, vw, vh = view
    left = max(vx, x)
    top = max(vy, y)
    right = min(vx + vw, x + w)
    bottom = min(vy + vh, y + h)
    if right > left and bottom > top:
        return (left, top, right - left, bottom - top)
    return rect


@dataclass
class UiaNode:
    """Pure snapshot of a cached UI Automation element."""

    handle: int = 0
    control_type: int = 0
    name: str = ""
    automation_id: str = ""
    help_text: str = ""
    value: str | None = None
    is_enabled: bool = True
    is_password: bool = False
    has_keyboard_focus: bool = False
    native_window: int = 0
    process_id: int = 0
    rect: tuple[int, int, int, int] = (0, 0, 0, 0)  # (x, y, w, h)
    class_name: str = ""
    is_dialog: bool = False
    is_modal: bool = False
    offscreen: bool = False
    first_read: bool = True
    patterns: Patterns = field(default_factory=Patterns)
    children: list[UiaNode] = field(default_factory=list)


def is_dialog_node(node: UiaNode) -> bool:
    return bool(node.is_dialog or node.is_modal or (node.control_type == CTRL_WINDOW and node.class_name == DIALOG_CLASS))


@dataclass
class AxNode:
    role: str
    title: str | None = None
    label: str | None = None
    id: str | None = None
    value: str | None = None
    enabled: bool = True
    secure: bool = False
    focused: bool = False
    owner: TargetBinding | None = None
    rect: tuple[int, int, int, int] = (0, 0, 0, 0)
    dialog: bool = False
    offscreen: bool = False
    first_read: bool = True
    children: list[AxNode] = field(default_factory=list)


@dataclass(frozen=True)
class AxElement:
    """Numbered row in an ElementTable (`#n role "title" @cx,cy`)."""

    n: int
    role: str
    x: int
    y: int
    w: int
    h: int
    title: str | None = None
    label: str | None = None
    id: str | None = None
    value: str | None = None
    enabled: bool = True
    dialog: str | None = None

    @property
    def center(self) -> tuple[int, int]:
        return (self.x + self.w // 2, self.y + self.h // 2)

    def to_compact_dict(self) -> dict[str, Any]:
        cx, cy = self.center
        data: dict[str, Any] = {
            "id": self.n,
            "role": self.role,
            "center": [cx, cy],
            "rect": [self.x, self.y, self.w, self.h],
            "enabled": self.enabled,
        }
        if self.title:
            data["name"] = self.title
        if self.value and self.value != self.title:
            data["value"] = self.value[:60]
        if self.dialog:
            data["dialog"] = self.dialog
        return data

    def to_prompt_line(self) -> str:
        cx, cy = self.center
        parts = [f"#{self.n} {self.role}"]
        label = self.title or self.label or self.id
        if label:
            parts.append(f'"{label[:60]}"')
        if self.value and self.value != label:
            parts.append(f'= "{self.value[:60]}"')
        if not self.enabled:
            parts.append("(disabled)")
        if self.dialog:
            parts.append(f'(dialog: "{self.dialog[:80]}")')
        parts.append(f"@{cx},{cy}")
        return " ".join(parts)


@dataclass
class ElementTable:
    table_id: str
    target: TargetBinding
    window_title: str
    elements: dict[int, AxElement]
    truncated: bool = False
    created_at: float = field(default_factory=time.monotonic)

    def get(self, element_id: int) -> AxElement | None:
        return self.elements.get(int(element_id))

    def to_lines(self, limit: int = MAX_ELEMENTS) -> list[str]:
        return [el.to_prompt_line() for el in list(self.elements.values())[:limit]]


def to_ax(node: UiaNode, start_time_fn: Callable[[int], int | None]) -> AxNode:
    """Convert `UiaNode` tree to `AxNode`, stripping password values and subtrees."""
    stamp = start_time_fn(node.process_id)
    owner = TargetBinding(pid=node.process_id, start_time=stamp) if stamp is not None else None
    secure = bool(node.is_password)
    return AxNode(
        role=control_role(node.control_type),
        title=clean_text(node.name),
        label=clean_text(node.help_text),
        id=clean_text(node.automation_id),
        value=None if secure else (clean_text(node.value) if node.value is not None else None),
        enabled=bool(node.is_enabled),
        secure=secure,
        focused=bool(node.has_keyboard_focus),
        owner=owner,
        rect=node.rect,
        dialog=(not secure) and is_dialog_node(node),
        offscreen=bool(node.offscreen),
        first_read=bool(node.first_read),
        children=[] if secure else [to_ax(c, start_time_fn) for c in node.children],
    )


def mark_focus_window(node: UiaNode, focus_hwnd: int) -> None:
    """Mark a password Edit whose native hwnd matches the target's focus window."""
    if focus_hwnd and node.native_window == focus_hwnd and node.is_password:
        node.has_keyboard_focus = True
    for child in node.children:
        mark_focus_window(child, focus_hwnd)


def dialog_text(root: AxNode, binding: TargetBinding) -> str:
    """Collect up to `MAX_DIALOG_CHARS` of dialog title + text nodes (skipping secrets/other PIDs)."""
    parts: list[str] = []
    own = root.title or root.label
    if own:
        parts.append(own)
    stack = list(reversed(root.children))
    seen = 0
    while stack and seen < MAX_DIALOG_NODES:
        node = stack.pop()
        seen += 1
        if node.secure or node.owner != binding:
            continue
        if node.role == "text":
            txt = node.title or node.value
            if txt:
                parts.append(txt)
        stack.extend(reversed(node.children))
    deduped: list[str] = []
    for p in parts:
        norm = " ".join(p.split())
        if norm and norm not in deduped:
            deduped.append(norm)
    return " ".join(deduped)[:MAX_DIALOG_CHARS]


def build_element_table(
    roots: Sequence[AxNode],
    binding: TargetBinding,
    table_id: str,
    window_title: str = "",
    max_elements: int = MAX_ELEMENTS,
    frame_size: tuple[int, int] | None = None,
) -> ElementTable:
    """Build a numbered, privacy-filtered ElementTable sorted controls-first in reading order."""
    found: list[tuple[int, AxNode, str | None]] = []

    def _walk(node: AxNode, dialog_ctx: str | None) -> None:
        if node.owner != binding:
            return
        x, y, w, h = node.rect
        cx, cy = x + w // 2, y + h // 2
        inside = w > 0 and h > 0 and (not node.offscreen)
        if inside and frame_size is not None:
            inside = 0 <= cx < frame_size[0] and 0 <= cy < frame_size[1]
        if node.secure:
            if inside and w > 1 and h > 1:
                found.append((0 if node.enabled else 1, node, None))
            return
        if node.role in CONTROLS:
            group = 0 if node.enabled else 1
        elif node.role in CONTENT:
            group = 2
        else:
            group = -1
        if group >= 0 and inside:
            found.append((group, node, dialog_ctx))
        own_dialog = dialog_text(node, binding) if node.dialog else ""
        inner_ctx = own_dialog or dialog_ctx
        for child in node.children:
            _walk(child, inner_ctx)

    for root in roots:
        _walk(root, None)

    found.sort(key=lambda item: (item[0], item[1].rect[1], item[1].rect[0]))
    limit = max(1, min(MAX_ELEMENTS, int(max_elements)))
    truncated = len(found) > limit
    elements: dict[int, AxElement] = {}
    for idx, (_, node, dlg) in enumerate(found[:limit], start=1):
        if node.secure:
            elements[idx] = AxElement(
                n=idx,
                role=SECURE_ROLE,
                x=node.rect[0],
                y=node.rect[1],
                w=node.rect[2],
                h=node.rect[3],
                enabled=node.enabled,
            )
        else:
            elements[idx] = AxElement(
                n=idx,
                role=node.role,
                x=node.rect[0],
                y=node.rect[1],
                w=node.rect[2],
                h=node.rect[3],
                title=node.title,
                label=node.label,
                id=node.id,
                value=node.value,
                enabled=node.enabled,
                dialog=dlg,
            )
    return ElementTable(
        table_id=table_id,
        target=binding,
        window_title=window_title,
        elements=elements,
        truncated=truncated,
    )


def types_into_secure(
    roots: Sequence[AxNode],
    binding: TargetBinding,
    clicked: tuple[int, int] | None = None,
) -> bool:
    """True if keyboard focus or `clicked` lies inside a password field of `binding`."""
    def _walk(node: AxNode) -> bool:
        if node.owner != binding:
            return False
        if node.secure:
            x, y, w, h = node.rect
            hit = clicked is not None and x <= clicked[0] < x + w and y <= clicked[1] < y + h
            return node.focused or hit
        return any(_walk(c) for c in node.children)

    return any(_walk(r) for r in roots)


def locate_element(
    roots: Sequence[UiaNode],
    target_el: AxElement,
    start_time_fn: Callable[[int], int | None],
    binding: TargetBinding,
) -> UiaNode | None:
    """Re-locate a previously listed `AxElement` within ±1 px (`stale_target` check)."""
    def _close(a: int, b: int) -> bool:
        return abs(a - b) <= 1

    def _rect_close(rect: tuple[int, int, int, int]) -> bool:
        return (
            _close(rect[0], target_el.x)
            and _close(rect[1], target_el.y)
            and _close(rect[2], target_el.w)
            and _close(rect[3], target_el.h)
        )

    def _walk(node: UiaNode) -> UiaNode | None:
        if node.process_id != binding.pid or start_time_fn(node.process_id) != binding.start_time:
            return None
        if node.offscreen:
            for child in node.children:
                hit = _walk(child)
                if hit is not None:
                    return hit
            return None
        if node.is_password:
            return node if (target_el.role == SECURE_ROLE and _rect_close(node.rect)) else None
        if (
            control_role(node.control_type) == target_el.role
            and clean_text(node.name) == target_el.title
            and clean_text(node.help_text) == target_el.label
            and clean_text(node.automation_id) == target_el.id
            and _rect_close(node.rect)
        ):
            return node
        for child in node.children:
            hit = _walk(child)
            if hit is not None:
                return hit
        return None

    for root in roots:
        hit = _walk(root)
        if hit is not None:
            return hit
    return None


@dataclass(frozen=True)
class PlannedUiaAction:
    kind: str  # invoke, toggle, select, expand, default_action, focus, set_value
    value: str = ""

    @property
    def via(self) -> str:
        if self.kind == "focus":
            return "ax-focus"
        if self.kind == "set_value":
            return "ax-value"
        return "ax-press"


def plan_uia_act(
    node: UiaNode,
    action: str,
    text: str = "",
    current_value: str | None = None,
    background: bool = True,
) -> tuple[PlannedUiaAction | None, str | None]:
    """Select the UIA pattern for an element action without touching the mouse (`uia::plan_act`)."""
    act = (action or "press").strip().lower()
    if background and node.is_password:
        return None, SECURE_BACKGROUND_FOCUS
    role = control_role(node.control_type)
    is_field = role in FIELD_ROLES
    if background:
        wants_focus = act == "focus" or (act == "press" and is_field)
        if wants_focus:
            return None, (
                "background_focus: focusing would steal the foreground in Background mode; "
                "use click coordinates or mode='drive'"
            )
    if node.is_password:
        if act in ("focus", "press"):
            return PlannedUiaAction("focus"), None
        return None, "bad_command: secure text fields are never read or typed by element"

    p = node.patterns
    if act == "focus":
        return PlannedUiaAction("focus"), None
    if act == "press":
        if p.invoke:
            return PlannedUiaAction("invoke"), None
        if p.toggle:
            return PlannedUiaAction("toggle"), None
        if p.selection_item:
            return PlannedUiaAction("select"), None
        if p.expand_collapse:
            return PlannedUiaAction("expand"), None
        if is_field:
            return PlannedUiaAction("focus"), None
        if p.default_action:
            return PlannedUiaAction("default_action"), None
        return None, "bad_command: element has no press action"
    if act in ("type", "insert"):
        if not p.value:
            return None, "bad_command: element takes no text via ValuePattern"
        if current_value is None:
            return None, "bad_command: could not read the current field value"
        return PlannedUiaAction("set_value", value=f"{current_value}{text}"), None
    return None, f"bad_command: unknown element action '{action}'"
