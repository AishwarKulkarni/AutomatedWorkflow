"""Windows UI Automation driver ported from Freefall (`win/ax.rs`, `win/input.rs`).

Features:
- `IUIAutomation2` 2 s connection/transaction timeouts when supported.
- Single `ElementFromHandleBuildCache` (`TreeScope_Subtree`) per top-level window.
- Bounded walk (`MAX_NODES=3000`, `MAX_SEEN=60000`, `MAX_DEPTH=40`) with view-rect offscreen narrowing.
- Password values are NEVER cached or read; password subtrees are dropped.
- Re-locates live elements within ±1 px before acting (`stale_target`) and runs pattern-first actions.
"""

from __future__ import annotations

import logging
import sys
import uuid
from typing import Any

from automation.elements import (
    CACHED_PROPERTIES,
    CTRL_COMBO_BOX,
    CTRL_DOCUMENT,
    CTRL_EDIT,
    DIALOG_PROPERTIES,
    MAX_DEPTH,
    MAX_ELEMENTS,
    ElementTable,
    Patterns,
    UiaBudget,
    UiaNode,
    build_element_table,
    clip_value,
    locate_element,
    mark_focus_window,
    narrow_view,
    plan_uia_act,
    reads_value,
    shown_in_view,
    to_ax,
)
from automation.win32 import TargetBinding, ensure_dpi_aware, memo_start_time

logger = logging.getLogger(__name__)

UIA_TIMEOUT_MS = 2_000
_TREE_SCOPE_SUBTREE = 7  # TreeScope_Subtree (Element | Children | Descendants)

_PAT_INVOKE = 10000
_PAT_VALUE = 10002
_PAT_SELECTION_ITEM = 10010
_PAT_EXPAND_COLLAPSE = 10005
_PAT_TEXT = 10014
_PAT_TOGGLE = 10015
_PAT_LEGACY_IACCESSIBLE = 10018

_PROP_IS_PASSWORD = 30019


def _safe_prop_bool(el: Any, prop_id: int, default: bool = False) -> bool:
    try:
        val = el.GetCachedPropertyValue(prop_id)
        if val is None:
            return default
        return bool(val)
    except Exception:
        return default


def _safe_prop_str(el: Any, prop_id: int) -> str:
    try:
        val = el.GetCachedPropertyValue(prop_id)
        return str(val) if val is not None else ""
    except Exception:
        return ""


def _safe_rect(el: Any) -> tuple[int, int, int, int]:
    try:
        r = el.CachedBoundingRectangle
        left = int(round(r.left))
        top = int(round(r.top))
        right = int(round(r.right))
        bottom = int(round(r.bottom))
        return (left, top, max(0, right - left), max(0, bottom - top))
    except Exception:
        return (0, 0, 0, 0)


def _create_uia_client(uia_mod: Any) -> Any:
    """Return `IUIAutomation` with `IUIAutomation2` timeouts applied when available."""
    client = uia_mod.uiautomation._AutomationClient.instance().IUIAutomation
    try:
        uia2 = client.QueryInterface(uia_mod.UIAutomationCore.IUIAutomation2)
        if uia2:
            uia2.SetConnectionTimeout(UIA_TIMEOUT_MS)
            uia2.SetTransactionTimeout(UIA_TIMEOUT_MS)
    except Exception:
        pass
    return client


def _build_cache_request(client: Any) -> Any:
    cache = client.CreateCacheRequest()
    for prop_id in CACHED_PROPERTIES:
        cache.AddProperty(prop_id)
    for prop_id in DIALOG_PROPERTIES:
        try:
            cache.AddProperty(prop_id)
        except Exception:
            pass
    cache.TreeScope = _TREE_SCOPE_SUBTREE
    cache.TreeFilter = client.ControlViewCondition
    return cache


def _query_patterns(live_el: Any, uia_mod: Any) -> Patterns:
    core = uia_mod.UIAutomationCore

    def _has(pattern_id: int, iface: Any) -> bool:
        try:
            raw = live_el.GetCurrentPattern(pattern_id)
            if not raw:
                return False
            return bool(raw.QueryInterface(iface))
        except Exception:
            return False

    has_default = False
    try:
        raw = live_el.GetCurrentPattern(_PAT_LEGACY_IACCESSIBLE)
        if raw:
            leg = raw.QueryInterface(core.IUIAutomationLegacyIAccessiblePattern)
            action_name = str(leg.CurrentDefaultAction or "").strip() if leg else ""
            has_default = bool(action_name)
    except Exception:
        has_default = False

    return Patterns(
        invoke=_has(_PAT_INVOKE, core.IUIAutomationInvokePattern),
        toggle=_has(_PAT_TOGGLE, core.IUIAutomationTogglePattern),
        selection_item=_has(_PAT_SELECTION_ITEM, core.IUIAutomationSelectionItemPattern),
        expand_collapse=_has(_PAT_EXPAND_COLLAPSE, core.IUIAutomationExpandCollapsePattern),
        value=_has(_PAT_VALUE, core.IUIAutomationValuePattern),
        default_action=has_default,
    )


def _read_value_pattern(live_el: Any, uia_mod: Any) -> tuple[str | None, bool]:
    """Return `(value, is_read_only)` for a non-password live element."""
    try:
        raw = live_el.GetCurrentPattern(_PAT_VALUE)
        if not raw:
            return None, False
        vp = raw.QueryInterface(uia_mod.UIAutomationCore.IUIAutomationValuePattern)
        if not vp:
            return None, False
        read_only = bool(vp.CurrentIsReadOnly)
        val = str(vp.CurrentValue) if vp.CurrentValue is not None else ""
        return val, read_only
    except Exception:
        return None, False


def _is_password_or_under(client: Any, el: Any, pid: int, max_depth: int = MAX_DEPTH) -> bool:
    """Fail-closed check whether `el` or any same-PID ancestor is a password field."""
    try:
        if bool(el.CurrentIsPassword):
            return True
    except Exception:
        return True
    try:
        walker = client.RawViewWalker
        cur = el
        for _ in range(max_depth):
            parent = walker.GetParentElement(cur)
            if not parent:
                return False
            parent_pid = int(parent.CurrentProcessId)
            if parent_pid != pid:
                return False
            if bool(parent.CurrentIsPassword):
                return True
            cur = parent
    except Exception:
        return True
    return True


def uia_holds_password(hwnd: int) -> bool:
    """Fail-closed check whether `hwnd` or any descendant is a password field."""
    if sys.platform != "win32" or not hwnd:
        return True
    try:
        import uiautomation as uia

        with uia.UIAutomationInitializerInThread():
            client = _create_uia_client(uia)
            el = client.ElementFromHandle(hwnd)
            if not el:
                return True
            if bool(el.CurrentIsPassword):
                return True
            cond = client.CreatePropertyCondition(_PROP_IS_PASSWORD, True)
            match = el.FindFirst(_TREE_SCOPE_SUBTREE, cond)
            return match is not None
    except Exception:
        return True


def read_text_snapshot(hwnd: int, target: TargetBinding, max_chars: int = 65_536) -> tuple[str, str | None, str] | None:
    """Read `(text, selection_or_none, source)` for typing readback (never on password fields)."""
    if sys.platform != "win32" or not hwnd:
        return None
    try:
        import uiautomation as uia

        with uia.UIAutomationInitializerInThread():
            client = _create_uia_client(uia)
            el = client.ElementFromHandle(hwnd)
            if not el:
                return None
            pid = int(el.CurrentProcessId)
            if pid != target.pid:
                return None
            ctype = int(el.CurrentControlType)
            if ctype not in (CTRL_EDIT, CTRL_COMBO_BOX, CTRL_DOCUMENT):
                return None
            if _is_password_or_under(client, el, pid):
                return None
            try:
                raw_tp = el.GetCurrentPattern(_PAT_TEXT)
                if raw_tp:
                    tp = raw_tp.QueryInterface(uia.UIAutomationCore.IUIAutomationTextPattern)
                    if tp:
                        doc = tp.DocumentRange
                        doc_text = str(doc.GetText(max_chars + 1) or "")
                        if len(doc_text.encode("utf-16-le")) // 2 > max_chars:
                            return None
                        sel_text: str | None = None
                        try:
                            sels = tp.GetSelection()
                            if sels and int(sels.Length) == 1:
                                s = str(sels.GetElement(0).GetText(max_chars + 1) or "")
                                if len(s.encode("utf-16-le")) // 2 <= max_chars:
                                    sel_text = s
                        except Exception:
                            sel_text = None
                        return (doc_text, sel_text, "text")
            except Exception:
                pass
            val, _ = _read_value_pattern(el, uia)
            if val is None or len(val.encode("utf-16-le")) // 2 > max_chars:
                return None
            return (val, None, "value")
    except Exception:
        return None


class WinUiaDriver:
    """Stateful UIA tree reader and pattern-first element actor."""

    def __init__(self) -> None:
        self._last_table: ElementTable | None = None
        self._last_nodes: list[UiaNode] = []
        self._store: list[Any] = []

    @property
    def last_table(self) -> ElementTable | None:
        return self._last_table

    def _walk_cached(
        self,
        el: Any,
        uia_mod: Any,
        store: list[Any],
        focus_hwnd: int,
        under_password: bool,
        depth: int,
        view: tuple[int, int, int, int] | None,
        budget: UiaBudget,
    ) -> UiaNode | None:
        budget.seen += 1
        first_read = budget.seen <= 3000
        rect = _safe_rect(el)
        try:
            is_off = bool(el.CachedIsOffscreen)
        except Exception:
            is_off = False
        try:
            is_pw = bool(el.CachedIsPassword)
        except Exception:
            is_pw = True  # Fail closed: unknown counts as secret.
        try:
            native_hwnd = int(el.CachedNativeWindowHandle or 0)
        except Exception:
            native_hwnd = 0
        try:
            has_focus = bool(el.CachedHasKeyboardFocus) or (bool(focus_hwnd) and native_hwnd == focus_hwnd)
        except Exception:
            has_focus = False

        in_view = (depth == 0) or (not is_off) or shown_in_view(rect, view)
        listed = in_view or is_pw or has_focus
        if listed:
            budget.kept += 1

        children: list[UiaNode] = []
        if depth < MAX_DEPTH and not budget.spent:
            next_under = under_password or is_pw
            next_view = narrow_view(view, rect) if in_view else view
            try:
                child_arr = el.GetCachedChildren()
                child_count = int(child_arr.Length) if child_arr is not None else 0
            except Exception:
                child_arr = None
                child_count = 0
            for idx in range(child_count):
                if budget.spent:
                    break
                try:
                    child_el = child_arr.GetElement(idx)
                except Exception:
                    continue
                child_node = self._walk_cached(
                    child_el, uia_mod, store, focus_hwnd, next_under, depth + 1, next_view, budget
                )
                if child_node is not None:
                    children.append(child_node)

        if not listed and not first_read and not children:
            return None

        try:
            ctype = int(el.CachedControlType or 0)
        except Exception:
            ctype = 0
        try:
            name = str(el.CachedName or "")
        except Exception:
            name = ""
        try:
            auto_id = str(el.CachedAutomationId or "")
        except Exception:
            auto_id = ""
        try:
            help_text = str(el.CachedHelpText or "")
        except Exception:
            help_text = ""
        try:
            enabled = bool(el.CachedIsEnabled)
        except Exception:
            enabled = False
        try:
            pid = int(el.CachedProcessId or 0)
        except Exception:
            pid = 0

        handle_idx = len(store)
        store.append(el)

        value: str | None = None
        if reads_value(ctype, is_pw, under_password):
            raw_val, _ = _read_value_pattern(el, uia_mod)
            if raw_val is not None:
                value = clip_value(raw_val)

        return UiaNode(
            handle=handle_idx,
            control_type=ctype,
            name=name,
            automation_id=auto_id,
            help_text=help_text,
            value=value,
            is_enabled=enabled,
            is_password=is_pw,
            has_keyboard_focus=has_focus,
            native_window=native_hwnd,
            process_id=pid,
            rect=rect,
            class_name=_safe_prop_str(el, 30012),
            is_dialog=_safe_prop_bool(el, 30174),
            is_modal=_safe_prop_bool(el, 30077),
            offscreen=(not listed),
            first_read=first_read,
            children=children,
        )

    def read_table(
        self,
        binding: TargetBinding,
        root_hwnds: list[int],
        window_title: str = "",
        max_elements: int = MAX_ELEMENTS,
        focus_hwnd: int = 0,
    ) -> ElementTable:
        """Read a fresh numbered `ElementTable` scoped to `binding`'s windows."""
        if sys.platform != "win32":
            table = ElementTable(table_id="empty", target=binding, window_title=window_title, elements={})
            self._last_table = table
            return table

        import uiautomation as uia

        ensure_dpi_aware()
        store: list[Any] = []
        nodes: list[UiaNode] = []
        budget = UiaBudget()
        start_fn = memo_start_time()
        if start_fn(binding.pid) != binding.start_time:
            raise RuntimeError("Target app exited before UIA read.")

        with uia.UIAutomationInitializerInThread():
            client = _create_uia_client(uia)
            cache = _build_cache_request(client)
            for hwnd in root_hwnds:
                if budget.spent:
                    break
                try:
                    root = client.ElementFromHandleBuildCache(hwnd, cache)
                except Exception:
                    continue
                if not root:
                    continue
                node = self._walk_cached(root, uia, store, focus_hwnd, False, 0, None, budget)
                if node is not None:
                    mark_focus_window(node, focus_hwnd)
                    nodes.append(node)

        ax_roots = [to_ax(n, start_fn) for n in nodes]
        table = build_element_table(
            ax_roots,
            binding=binding,
            table_id=uuid.uuid4().hex[:8],
            window_title=window_title,
            max_elements=max_elements,
        )
        self._store = store
        self._last_nodes = nodes
        self._last_table = table
        return table

    def act_element(
        self,
        element_id: int,
        action: str = "press",
        text: str = "",
        background: bool = True,
    ) -> dict[str, Any]:
        """Re-locate `#element_id` (±1 px) and execute its UIA pattern without touching the mouse."""
        if sys.platform != "win32":
            return {"success": False, "error": "Windows UI Automation requires win32."}
        table = self._last_table
        if table is None:
            return {"success": False, "error": "stale_target: no element table available; call list_ui_elements first."}
        el_info = table.get(element_id)
        if el_info is None:
            return {"success": False, "error": f"stale_target: element #{element_id} not in current table."}

        start_fn = memo_start_time()
        found = locate_element(self._last_nodes, el_info, start_fn, table.target)
        if found is None or found.handle >= len(self._store):
            return {"success": False, "error": f"stale_target: element #{element_id} moved or disappeared."}

        import uiautomation as uia

        with uia.UIAutomationInitializerInThread():
            live = self._store[found.handle]
            patterns = _query_patterns(live, uia)
            candidate = UiaNode(
                handle=found.handle,
                control_type=found.control_type,
                name=found.name,
                automation_id=found.automation_id,
                help_text=found.help_text,
                is_enabled=found.is_enabled,
                is_password=found.is_password,
                has_keyboard_focus=found.has_keyboard_focus,
                native_window=found.native_window,
                process_id=found.process_id,
                rect=found.rect,
                patterns=patterns,
            )
            current_val: str | None = None
            if (action or "").strip().lower() in ("type", "insert") and not candidate.is_password:
                val, read_only = _read_value_pattern(live, uia)
                if read_only:
                    return {"success": False, "error": "bad_command: the field is read-only."}
                current_val = val

            planned, err = plan_uia_act(
                candidate, action=action, text=text, current_value=current_val, background=background
            )
            if err or planned is None:
                return {"success": False, "error": err or "bad_command: action refused."}

            core = uia.UIAutomationCore
            try:
                if planned.kind == "invoke":
                    live.GetCurrentPattern(_PAT_INVOKE).QueryInterface(core.IUIAutomationInvokePattern).Invoke()
                elif planned.kind == "toggle":
                    live.GetCurrentPattern(_PAT_TOGGLE).QueryInterface(core.IUIAutomationTogglePattern).Toggle()
                elif planned.kind == "select":
                    live.GetCurrentPattern(_PAT_SELECTION_ITEM).QueryInterface(core.IUIAutomationSelectionItemPattern).Select()
                elif planned.kind == "expand":
                    live.GetCurrentPattern(_PAT_EXPAND_COLLAPSE).QueryInterface(core.IUIAutomationExpandCollapsePattern).Expand()
                elif planned.kind == "default_action":
                    live.GetCurrentPattern(_PAT_LEGACY_IACCESSIBLE).QueryInterface(core.IUIAutomationLegacyIAccessiblePattern).DoDefaultAction()
                elif planned.kind == "focus":
                    live.SetFocus()
                elif planned.kind == "set_value":
                    live.GetCurrentPattern(_PAT_VALUE).QueryInterface(core.IUIAutomationValuePattern).SetValue(planned.value)
            except Exception as exc:
                return {"success": False, "error": f"uia act failed: {exc}"}

            return {
                "success": True,
                "id": element_id,
                "via": planned.via,
                "action": planned.kind,
                "role": el_info.role,
                "name": el_info.title or "",
            }
