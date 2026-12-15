"""Readiness facts owned by the Testing control plane: OpenCode readiness comes from the Sign-in store, not the env."""

from sandbox.apps._store import FactoryStateStore
from sandbox.sign_ins import SignIns
from sandbox.testing._prerequisites import PrerequisiteChecker


def test_opencode_sign_in_prerequisite_tracks_eligible_sign_ins_and_ignores_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCODE_GO_API_KEY", "env-key-never-a-sign-in-0001")
    store = FactoryStateStore(root_dir=tmp_path)
    checker = PrerequisiteChecker(store)

    missing = checker.check("opencode_sign_in")
    assert (missing["key"], missing["status"], missing["detail"]) == (
        "opencode_sign_in", "missing", "Provider Sign-in opencode is signed in")

    signs = SignIns(store.database)
    card = signs.create_account("opencode", "OpenCode")
    sign_in_id = card["sign_ins"][0]["id"]
    signs.set_credentials(sign_in_id, {"key": b"sk-test-0123456789abcdef"})
    assert checker.check("opencode_sign_in")["status"] == "ready"

    signs.mark_sign_in_required(sign_in_id)
    assert checker.check("opencode_sign_in")["status"] == "missing"
