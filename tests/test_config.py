from __future__ import annotations

import json
import pytest

from core.config import ConfigStore, DEFAULT_PREFERENCES, atomic_write_json


def test_preferences_round_trip_and_corrupt_recovery(tmp_path):
    store = ConfigStore(tmp_path)
    prefs = store.load_preferences()
    assert prefs["review_mode"] == "matters"
    assert prefs["hotkeys"]["voice"] == "`"

    prefs["review_mode"] = "all"
    prefs["onboarded"] = True
    store.save_preferences(prefs)

    reloaded = store.load_preferences()
    assert reloaded["review_mode"] == "all"
    assert reloaded["onboarded"] is True

    # Simulate corrupt JSON file
    store.prefs_path.write_text("{bad json", encoding="utf-8")
    recovered = store.load_preferences()
    assert recovered["review_mode"] == DEFAULT_PREFERENCES["review_mode"]
    assert store.prefs_path.with_suffix(".json.corrupt").exists()


def test_preferences_refuse_plaintext_secrets(tmp_path):
    store = ConfigStore(tmp_path)
    with pytest.raises(ValueError):
        store.save_preferences({"provider": "openai", "openai_api_key": "sk-secret"})
    with pytest.raises(ValueError):
        store.save_preferences({"provider": "custom", "token": "abc"})


def test_chats_persist_and_clear_atomically(tmp_path):
    store = ConfigStore(tmp_path)
    assert store.load_chats() == []

    store.save_chats([
        {"role": "user", "content": "Hello"},
        {"role": "assistant", "content": "Hi."},
        {"role": "system", "content": "ignored"},
    ])
    assert store.load_chats() == [
        {"role": "user", "content": "Hello"},
        {"role": "assistant", "content": "Hi."},
    ]

    store.clear_chats()
    assert store.load_chats() == []


def test_atomic_write_leaves_no_tmp_files(tmp_path):
    target = tmp_path / "data.json"
    atomic_write_json(target, {"ok": True})
    assert json.loads(target.read_text(encoding="utf-8")) == {"ok": True}
    assert list(tmp_path.glob("*.tmp")) == []
