"""Scratchpad Issue readiness for merged and fallback Writing Model entries (ADR 0235 acceptance criterion 6)."""

import copy

import pytest

from sandbox.agent_config import _state
from sandbox.agent_config._core import load_default
from sandbox.apps._store import FactoryStateStore
from sandbox.sign_ins import SignIns
from sandbox.writing_model._catalog import writing_model_options

pytestmark = pytest.mark.slow_sandbox

CODEX_FILES = {"auth.json": b'{"tokens":{"access_token":"synthetic-codex"}}'}


def _entry(entry_id: str, **changes):
    base = next(row for row in load_default()["models"]["writing"] if row["id"] == entry_id)
    return {**base, **changes}


def _save_writing(store, writing: list) -> None:
    store.save_agent_config({"models": {"builder": load_default()["models"]["builder"], "writing": writing}})


def _ready_codex(store) -> None:
    signs = SignIns(store.database)
    card = signs.create_account("codex", "Codex")
    signs.set_credentials(card["sign_ins"][0]["id"], CODEX_FILES, identity="codex@example.test")


def _options(store) -> dict:
    return {option.id: option for option in writing_model_options({}, store)}


def test_a_merged_override_is_ready_under_the_merged_label_when_its_provider_is_ready(tmp_path):
    store = FactoryStateStore(root_dir=tmp_path)
    _save_writing(store, [
        _entry("antigravity-helium"),
        _entry("codex-luna", label="Codex · Mine"),
        _entry("claude-haiku"), _entry("opencode-go-deepseek"),
    ])
    _ready_codex(store)

    codex = _options(store)["codex-luna"]

    assert codex.label == "Codex · Mine"
    assert codex.provider == "codex"
    assert (codex.issues_ready, codex.issues_detail) == (True, "Codex sign-in is ready")


def test_an_operator_addition_is_offered_and_ready_only_when_its_provider_is_ready(tmp_path):
    store = FactoryStateStore(root_dir=tmp_path)
    addition = {**_entry("codex-luna"), "id": "custom-codex", "model": "custom-model", "label": "Codex · Custom"}
    _save_writing(store, [*load_default()["models"]["writing"], addition])

    # Without a Codex sign-in the addition is not offered: the catalog never offers an entry it cannot run.
    assert "custom-codex" not in _options(store)

    _ready_codex(store)
    custom = _options(store)["custom-codex"]
    assert custom.label == "Codex · Custom"
    assert (custom.issues_ready, custom.issues_detail) == (True, "Codex sign-in is ready")


def test_a_fallback_target_reports_its_own_readiness_and_the_removed_selection_is_not_offered(tmp_path, monkeypatch):
    store = FactoryStateStore(root_dir=tmp_path)
    store.save_agent_config({"writing_model": {"selected": "opencode-go-deepseek", "effort": "high"}})
    changed = copy.deepcopy(load_default())
    changed["models"]["writing"] = [row for row in changed["models"]["writing"] if row["id"] != "opencode-go-deepseek"]
    monkeypatch.setattr(_state, "load_default", lambda: changed)

    effective, _ = store.get_agent_config()
    options = {option.id: option for option in writing_model_options({}, store, effective["writing_model"]["selected"])}

    assert effective["writing_model"]["selected"] == "antigravity-helium"
    assert "opencode-go-deepseek" not in options
    fallback = options["antigravity-helium"]
    # The fallback target is the Built-in Default; it is ready only when its own sign-in is, never the removed entry's.
    assert fallback.is_default is True
    assert fallback.issues_ready is False
    assert fallback.issues_detail
