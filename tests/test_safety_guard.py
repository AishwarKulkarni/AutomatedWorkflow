from __future__ import annotations

from core.commands import ActionStep
from core.safety import (
    ApprovalPolicy,
    Guard,
    classify_risk,
    escape_invisible_chars,
    needs_hand,
    patch_matches,
    redact_sensitive_text,
)
from drivers.base import Rect, UserInputState, WindowInfo
from tests.fakes import FakeDriver, make_solid_frame


def test_risk_priority_and_effect_escalation_only():
    # Model says "none", local sees "Delete permanently" -> stays "delete"
    step_del = ActionStep(action="click", effect="none", x=100, y=100)
    assert classify_risk(step_del, target_label="Delete permanently") == "delete"

    # Model escalates benign button label to "pay" -> becomes "pay"
    step_pay = ActionStep(action="click", effect="pay", x=100, y=100)
    assert classify_risk(step_pay, target_label="Continue") == "pay"

    # Enter in terminal = run; Enter in chat = send
    enter = ActionStep(action="press", effect="none", key="enter")
    assert classify_risk(enter, exe_name="powershell.exe") == "run"
    assert classify_risk(enter, exe_name="discord.exe") == "send"

    # Hand-only gate
    assert needs_hand("pay", target_label="Buy Now") is True
    assert needs_hand("delete", target_label="Delete") is True
    assert needs_hand("run", target_label="Run") is True
    assert needs_hand("unknown", target_label="Mystery") is True
    assert needs_hand("send", target_label="Send") is False
    assert needs_hand("move", target_label="Rename") is False


def test_verify_before_input_fails_closed_on_cancel_focus_patch_target_replay():
    driver = FakeDriver()
    guard = Guard()
    step = ActionStep(action="click", effect="unknown", x=500, y=500, control_id="ctrl-1")
    snap = guard.capture_focus(driver, step)

    # Cancelled during wait
    assert guard.verify_before_input(driver, step, snap, is_cancelled=lambda: True).ok is False

    # User started typing
    driver.input_state = UserInputState(key_down=True)
    assert guard.verify_before_input(driver, step, snap).ok is False
    driver.input_state = UserInputState()

    # Focus changed (different PID / exe)
    driver.window = WindowInfo(hwnd=9999, pid=7777, exe_path=r"C:\other.exe", exe_name="other.exe", title="Other", bounds=Rect(0, 0, 800, 600))
    assert guard.verify_before_input(driver, step, snap).ok is False
    driver = FakeDriver()

    # Target control replaced
    assert guard.verify_before_input(driver, step, snap, current_control_id="ctrl-2").ok is False

    # Screen pixel patch changed
    driver.frame = make_solid_frame(color=(255, 255, 255))
    assert guard.verify_before_input(driver, step, snap).ok is False
    driver.frame = make_solid_frame()

    # Replay prevention on failed fingerprint
    assert guard.verify_before_input(driver, step, snap).ok is True
    guard.mark_failed(step, snap)
    assert guard.verify_before_input(driver, step, snap).ok is False


def test_multi_chunk_typed_text_quoted_and_unicode_escaped():
    guard = Guard()
    guard.start_task()
    guard.record_typed_chunk("hello\u200b ")
    guard.record_typed_chunk("world\u202e\n")

    enter = ActionStep(action="press", effect="send", key="enter")
    req = guard.make_approval_request(enter, risk="send", exe_name="slack.exe")
    assert "[U+200B]" in req.facts.detail_text
    assert "[U+202E]" in req.facts.detail_text
    assert "hello" in req.facts.detail_text
    assert "world" in req.facts.detail_text
    assert "↵" in req.facts.detail_text

    # Single-use token replay rejected
    assert guard.consume_approval_decision(req, approved=True, source="mouse").ok is True
    assert guard.consume_approval_decision(req, approved=True, source="mouse").ok is False


def test_voice_cannot_approve_hand_only_and_never_resets_on_provider_switch():
    guard = Guard(policy=ApprovalPolicy.NEVER)
    step = ActionStep(action="click", effect="pay", x=10, y=10)
    req = guard.make_approval_request(step, risk="pay", exe_name="chrome.exe", target_label="Pay $50")
    assert req.voice_allowed is False
    assert guard.consume_approval_decision(req, approved=True, source="voice").ok is False

    assert guard.reset_never_on_provider_change() is True
    assert guard.policy == ApprovalPolicy.MATTERS

    # Mandatory reviews even under NEVER
    guard.policy = ApprovalPolicy.NEVER
    must_ask, _ = guard.needs_review(step, target_label="OK", is_numbered_control=True)
    assert must_ask is True
    must_ask_wf, _ = guard.needs_review(step, target_label="Delete", is_sensitive_workflow=True)
    assert must_ask_wf is True


def test_patch_matches_and_redaction():
    a = bytes([10, 10, 10]) * 1000
    b = bytes([10, 10, 10]) * 1000
    c = bytes([250, 250, 250]) * 1000
    assert patch_matches(a, b) is True
    assert patch_matches(a, c) is False

    redacted = redact_sensitive_text("email a@b.com key sk-1234567890abcdef code 123456")
    assert "a@b.com" not in redacted
    assert "sk-1234567890abcdef" not in redacted
    assert "123456" not in redacted
    assert escape_invisible_chars("a\u200bb") == "a[U+200B]b"
