"""The Modal import: each slot's saved login becomes one Sign-in per identity, and only names and counts come back."""

import json

from sign_in_volumes_support import slot_files
import pytest

pytestmark = pytest.mark.slow_sandbox

SECRET_MARKERS = ("synthetic-access", "synthetic-refresh", "synthetic-claude")


def _prefixes(monkeypatch):
    monkeypatch.setenv("CODEX_PROFILE_VOLUME_PREFIX", "factory-codex")
    monkeypatch.setenv("CLAUDE_PROFILE_VOLUME_PREFIX", "factory-claude")


def test_each_distinct_identity_becomes_one_sign_in(h, monkeypatch):
    _prefixes(monkeypatch)
    h.modal.put("factory-codex-a", slot_files("codex", "a@example.test"))
    h.modal.put("factory-codex-c", slot_files("codex", "a@example.test"))  # the same account saved twice
    h.modal.put("factory-claude-a", slot_files("claude", "c@example.test"))
    h.modal.put("factory-claude-c", {})

    report = h.service.import_logins()

    assert report["counts"] == {"imported": 2, "already_present": 1, "skipped": 1}
    assert {(item["provider"], item["account"]) for item in report["imported"]} == {
        ("codex", "a@example.test"), ("claude", "c@example.test")}
    assert report["skipped"] == [{"provider": "claude", "volume": "factory-claude-c", "reason": "no_saved_login"}]
    text = json.dumps(report)
    assert not any(marker in text for marker in SECRET_MARKERS)
    assert [row["eligible"] for row in h.signs.eligibility("codex")] == [True]


def test_a_second_import_adds_nothing(h, monkeypatch):
    _prefixes(monkeypatch)
    h.modal.put("factory-codex-a", slot_files("codex", "a@example.test"))
    h.service.import_logins()
    again = h.service.import_logins()
    assert again["counts"] == {"imported": 0, "already_present": 1, "skipped": 3}
    assert len(h.signs.accounts("codex")) == 1


def test_a_slot_in_use_or_without_an_identity_is_skipped(h, monkeypatch, launching):
    _prefixes(monkeypatch)
    h.sign_in("codex", "held@example.test")
    h.modal.put("factory-codex-c", {"/codex-home/auth.json": b'{"tokens":{}}'})
    with launching("sb-1") as launch:
        assert launch.copies.label("codex") == "A"  # the launch now holds slot A
        report = h.service.import_logins()
    assert {"provider": "codex", "volume": "factory-codex-a", "reason": "in_use"} in report["skipped"]
    assert {"provider": "codex", "volume": "factory-codex-c", "reason": "no_identity"} in report["skipped"]
    assert report["imported"] == []


def test_a_profile_without_its_volumes_reports_no_saved_login(h, monkeypatch):
    _prefixes(monkeypatch)
    report = h.service.import_logins()
    assert report["counts"]["imported"] == 0
    assert all(item["reason"] == "no_saved_login" for item in report["skipped"])
