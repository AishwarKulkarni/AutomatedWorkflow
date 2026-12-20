"""Notch safety core: sanitization, risk classification, Approval Sheet text, and Guard."""

from core.safety.cost import RISK_PRIORITY, classify_risk, escalate_risk, needs_hand
from core.safety.guard import ApprovalPolicy, ApprovalRequest, FocusSnapshot, Guard, GuardDecision, patch_matches
from core.safety.map import format_untrusted_controls, hit_test_control, redact_sensitive_text, sanitize_control_name
from core.safety.question import build_approval_facts, escape_invisible_chars

__all__ = [
    "ApprovalPolicy",
    "ApprovalRequest",
    "FocusSnapshot",
    "Guard",
    "GuardDecision",
    "RISK_PRIORITY",
    "build_approval_facts",
    "classify_risk",
    "escalate_risk",
    "escape_invisible_chars",
    "format_untrusted_controls",
    "hit_test_control",
    "needs_hand",
    "patch_matches",
    "redact_sensitive_text",
    "sanitize_control_name",
]
