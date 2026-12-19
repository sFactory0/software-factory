"""The Writing Model's OpenCode adapter: a paid model reads the key under a shared lease for the call; a free one needs none."""

from types import SimpleNamespace

import pytest

from opencode_support import KEY
from sandbox.writing_model import _run
from sandbox.writing_model._errors import WritingModelUnavailable

PAID = {"provider": "opencode", "model": "opencode-go/paid-model", "effort": "low"}
FREE = {"provider": "opencode", "model": "free-model", "effort": "low"}


@pytest.fixture
def calls(signs, monkeypatch):
    """Records each model call: the key it was given, and the Writing Model leases held while it ran."""
    seen = {"keys": [], "holders": []}

    def fake_run(model, prompt, *, api_key, effort):
        seen["keys"].append(api_key)
        seen["holders"].append(sorted(lease["label"] for card in signs.accounts("opencode")
                                      for sign_in in card["sign_ins"] for lease in sign_in["leases"]))
        return '{"ok": true}'

    monkeypatch.setattr(_run, "run_opencode", fake_run)
    return seen


def test_a_paid_model_gets_the_saved_key_while_holding_a_shared_lease_for_the_call(signs, card, calls):
    store = SimpleNamespace(database=signs.database)

    assert _run._ADAPTERS["opencode"](PAID, "draft prompt", store) == '{"ok": true}'

    assert calls["keys"] == [KEY]
    assert calls["holders"] == [["Writing Model"]]
    assert all(card_["sign_ins"][0]["leases"] == [] for card_ in signs.accounts("opencode"))


def test_a_free_model_needs_no_key_and_takes_no_lease(signs, calls):
    store = SimpleNamespace(database=signs.database)

    _run._ADAPTERS["opencode"](FREE, "draft prompt", store)

    assert calls["keys"] == [None] and calls["holders"] == [[]]


def test_a_paid_model_without_a_usable_key_says_what_to_do_and_calls_nothing(signs, card, calls):
    signs.mark_sign_in_required(card)
    store = SimpleNamespace(database=signs.database)

    with pytest.raises(WritingModelUnavailable, match="OpenCode Go sign-in is required"):
        _run._ADAPTERS["opencode"](PAID, "draft prompt", store)
    assert calls["keys"] == []
