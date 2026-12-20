from __future__ import annotations

import pytest

from core.config import ConfigStore, DEFAULT_PREFERENCES
from core.options import set_option
from core.secrets import InMemorySecretBackend, SecretVault
from core.workflows import WorkflowStore, extract_placeholders, render_workflow_steps
from ui.ui import Notch


def test_options_allowlist_and_never_reset_on_provider_or_url_change():
    prefs = dict(DEFAULT_PREFERENCES)
    prefs = set_option(prefs, "review_mode", "never")
    assert prefs["review_mode"] == "never"

    # Switching provider resets Never -> matters
    prefs = set_option(prefs, "provider", "openai")
    assert prefs["review_mode"] == "matters"

    prefs = set_option(prefs, "review_mode", "never")
    prefs = set_option(prefs, "custom_base_url", "https://other.example.com/v1")
    assert prefs["review_mode"] == "matters"

    with pytest.raises(ValueError):
        set_option(prefs, "unknown_option", 123)
    with pytest.raises(ValueError):
        set_option(prefs, "provider", "evil_provider")


def test_workflows_templates_atomic_store_and_voice_restrictions(tmp_path):
    store = WorkflowStore(tmp_path)
    wf = store.save("Open report", ["open downloads", "click {{file_name}}"], source="ui")
    assert wf.placeholders == ["file_name"]
    assert wf.has_sensitive_steps is True

    assert extract_placeholders(["open {{folder}}", "open {{folder}}"]) == ["folder"]
    rendered = render_workflow_steps(list(wf.steps), {"file_name": "Q4.pdf"})
    assert rendered == ["open downloads", "click Q4.pdf"]

    with pytest.raises(ValueError, match="Missing"):
        render_workflow_steps(list(wf.steps), {})

    # Voice cannot save or delete workflows (WF-2)
    with pytest.raises(PermissionError):
        store.save("Sneaky", ["scroll down"], source="voice")
    with pytest.raises(PermissionError):
        store.delete("Open report", source="voice")

    assert store.delete("Open report", source="ui") is True
    assert store.load_all() == {}


def test_expanded_organisms_view_switcher_settings_workflows_and_setup(qapp, tmp_path):
    store = ConfigStore(tmp_path)
    wf_store = WorkflowStore(tmp_path)
    vault = SecretVault(backend=InMemorySecretBackend())
    notch = Notch(config_store=store, workflow_store=wf_store, secret_vault=vault)
    try:
        notch.expand()
        assert notch.view_switcher.active_tab == "chat"
        assert notch.new_chat_btn.isHidden() is False

        # Switch to Workflows and save a template
        notch.switch_view("workflows")
        assert notch.workflows_page.isHidden() is False
        assert notch.new_chat_btn.isHidden() is True
        notch.workflows_page.name_input.setText("Morning")
        notch.workflows_page.steps_input.setPlainText("open downloads\nscroll down")
        notch.workflows_page.save_btn.click()
        assert "Morning" in wf_store.load_all()

        # Switch to Settings, save API key via vault (zero plaintext in preferences.json)
        notch.switch_view("settings")
        assert notch.settings_page.isHidden() is False
        notch.settings_page.key_input.setText("sk-vault-only-key")
        notch.settings_page._on_save_key()
        assert "sk-vault-only-key" not in store.prefs_path.read_text(encoding="utf-8") if store.prefs_path.exists() else True

        # Switch voice hotkey via preset
        notch.settings_page.hotkey_preset_selected.emit("Ctrl+`")
        assert notch.preferences["hotkeys"]["voice"] == "Ctrl+`"

        # Walk through all 6 Setup steps
        notch._open_setup()
        assert notch.setup_page.current_step == "welcome"
        for _ in range(5):
            notch.setup_page.next_step()
        assert notch.setup_page.current_step == "practice"
        for command in ("scroll down", "open downloads", "show numbers"):
            notch.setup_page.practice_result(command, "Completed.", True)
        notch.setup_page.next_step()
        assert notch.setup_page.current_step == "ready"
        notch.setup_page.next_step()
        assert notch.preferences["onboarded"] is True
        assert notch.view_switcher.active_tab == "chat"
    finally:
        notch.close()
