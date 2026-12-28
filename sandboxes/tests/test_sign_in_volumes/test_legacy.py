"""A claim file left by the retired Sign-in Pool keeps its slot busy until its sandbox is verifiably stopped."""

import json

from sandbox.sign_in_volumes._modal import FINISHED, RUNNING, UNKNOWN
import pytest

pytestmark = pytest.mark.slow_sandbox


def _claim(name: str) -> bytes:
    return json.dumps({"name": name, "app": "repo", "id": None, "reserved_at": "2020-01-01T00:00:00+00:00"}).encode()


def test_a_running_legacy_claim_keeps_its_slot_busy(h, launching):
    h.sign_in("codex", "a@example.test")
    h.modal.put("factory-codex-a", {"/owner.json": _claim("legacy-1")})
    h.modal.verdicts["legacy-1"] = RUNNING
    with launching("sb-1") as launch:
        assert launch.copies.label("codex") == "C"
    assert ("legacy-1", "codex_attempt") in h.modal.liveness_calls


def test_a_stopped_legacy_claim_frees_its_slot(h, launching):
    h.sign_in("codex", "a@example.test")
    h.modal.put("factory-codex-a", {"/owner.json": _claim("legacy-1")})
    h.modal.verdicts["legacy-1"] = FINISHED
    with launching("sb-1") as launch:
        assert launch.copies.label("codex") == "A"


def test_an_unreadable_legacy_claim_keeps_its_slot_busy(h, launching):
    h.sign_in("codex", "a@example.test")
    h.modal.put("factory-codex-a", {"/owner.json": b"{not json"})
    with launching("sb-1") as launch:
        assert launch.copies.label("codex") == "C"


def test_an_unconfirmed_legacy_claim_keeps_its_slot_busy(h, launching):
    h.sign_in("codex", "a@example.test")
    h.modal.put("factory-codex-a", {"/owner.json": _claim("legacy-1")})
    h.modal.verdicts["legacy-1"] = UNKNOWN
    with launching("sb-1") as launch:
        assert launch.copies.label("codex") == "C"
