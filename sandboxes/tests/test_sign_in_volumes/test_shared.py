"""Shared Sign-ins: no Volume and no save-back; the launch receives an environment secret, and the lease ends with the sandbox."""

import modal

from sandbox.sign_in_volumes._modal import FINISHED
from sign_in_volumes_support import synthetic_files


def _antigravity(h):
    account = h.signs.create_account("antigravity", "Google")
    sign_in_id = account["sign_ins"][0]["id"]
    h.signs.set_credentials(sign_in_id, synthetic_files("antigravity"), identity="subject-1")
    return sign_in_id


def test_a_shared_sign_in_mounts_nothing_and_adds_an_environment_secret(h, launching, monkeypatch):
    _antigravity(h)
    secrets = []
    monkeypatch.setattr(modal.Secret, "from_dict", staticmethod(lambda values, **kwargs: secrets.append(values) or object()))
    with launching("sb-1") as launch:
        launch.copies.bind("sb-obj-1")
        assert set(launch.volumes) <= {"/root/.codex-profile", "/root/.claude-profile"}  # no Volume for shared
        assert len(launch.copies.secrets) == 1
        assert "ANTIGRAVITY_TOKENS" in secrets[0]
        assert "synthetic-antigravity" in secrets[0]["ANTIGRAVITY_TOKENS"]
        assert any(line == "Antigravity Sign-in: Sign-in" for line in launch.logs) or any(
            line.startswith("Antigravity Sign-in: ") and "none" not in line for line in launch.logs)
    h.modal.verdicts["sb-1"] = FINISHED
    assert h.service.reconcile() == {"collected": 1}
    assert [row["eligible"] for row in h.signs.eligibility("antigravity")] == [True]


def test_a_shared_provider_without_a_sign_in_is_recorded_not_leased(h, launching):
    with launching("sb-1") as launch:
        assert launch.copies.report()[2] == {"provider": "antigravity", "sign_in_id": None, "name": None,
                                             "reason": "none_configured"}
        assert launch.copies.secrets == []
