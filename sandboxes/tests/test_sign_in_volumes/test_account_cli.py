"""The CLI path for selected accounts: the Factory Backend answers with one entry per lease, the CLI rebuilds the lists in
order, a partial rebuild gives every lease back, and a refused account reaches the CLI as the same stop."""

import json
from types import SimpleNamespace

import httpx
import pytest

from sandbox.sign_in_volumes import _launch, working_copies_for_launch
from sandbox.sign_in_volumes._launch import _wire
from sandbox.sign_in_volumes._modal import RUNNING
from sandbox.sign_in_volumes._transport import FactoryBackendTransport
from sandbox.sign_ins import SelectedAccountUnavailable

pytestmark = pytest.mark.slow_sandbox

CONFIG = {"MODAL_SANDBOX_ENDPOINT_URL": "https://factory.example.test", "WEB_UI_USERNAME": "u", "WEB_UI_PASSWORD": "p"}
SECRETS = ("synthetic-access", "synthetic-refresh")
ENTRY_KEYS = {"provider", "sign_in_id", "name", "reason", "lease_token", "slot", "volume", "volume_id", "environment",
              "account_id", "account_name", "primary"}


class FakeResponse:
    def __init__(self, status_code: int, body) -> None:
        self.status_code, self._body = status_code, body

    def json(self):
        return self._body

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPError("refused")


@pytest.fixture
def prefixes(monkeypatch):
    monkeypatch.setenv("CODEX_PROFILE_VOLUME_PREFIX", "factory-codex")
    monkeypatch.setenv("CLAUDE_PROFILE_VOLUME_PREFIX", "factory-claude")


def _codex(h, name: str, identity: str) -> str:
    return h.account_of(h.sign_in("codex", identity, name=name))


def _backend(h, monkeypatch, *, reply=None, released=None):
    """The Factory Backend's routes called in-process. ``reply`` may edit the claim reply before the CLI sees it."""

    class Backend:
        def __init__(self, config):
            pass

        def launch(self, body):
            answer = h.service.claim_for_cli(body)
            return reply(answer) if reply else answer

        def bind(self, token, body):
            return {"bound": h.service.bind(token, body["sandbox_name"], body["sandbox_id"])}

        def release(self, token, body):
            if released is not None:
                released.append(token)
            return h.service.release(token)

    monkeypatch.setattr(_launch, "FactoryBackendTransport", Backend)
    monkeypatch.setattr(_launch, "ModalAdapter", lambda: h.modal)


def test_the_cli_reply_has_one_entry_per_lease_primary_first_then_one_per_unleased_provider(h, prefixes):
    work = _codex(h, "Work", "work@example.test")
    personal = _codex(h, "Personal", "personal@example.test")
    reply = h.service.claim_for_cli({"sandbox_name": "sb-1", "app_name": "repo", "sign_ins": {"codex": [personal, work]}})
    entries = reply["providers"]
    assert [(entry["provider"], entry["account_name"], entry["primary"], entry["slot"]) for entry in entries] == [
        ("codex", "Work", True, "A"), ("codex", "Personal", False, "C"), ("claude", None, False, None)]
    assert all(set(entry) == ENTRY_KEYS for entry in entries)
    assert entries[2]["reason"] == "none_configured" and entries[2]["lease_token"] is None
    assert not any(secret in json.dumps(reply) for secret in SECRETS)


def test_the_cli_rebuilds_every_granted_account_in_order_and_mounts_each(h, prefixes, monkeypatch):
    work = _codex(h, "Work", "work@example.test")
    personal = _codex(h, "Personal", "personal@example.test")
    _backend(h, monkeypatch)
    env, volumes, tags, logs = {}, {}, {"instance_name": "sb-1", "app_name": "repo"}, []
    request = SimpleNamespace(profile=None, sign_ins={"codex": [personal, work]})
    h.modal.verdicts["sb-1"] = RUNNING
    with working_copies_for_launch(CONFIG, request, None, env, volumes, tags, logs.append, in_process=False) as copies:
        assert [(row["account_name"], row["primary"], row["instance_id"]) for row in copies.report()
                if row["provider"] == "codex"] == [("Work", True, "codex"), ("Personal", False, "codex-personal")]
        assert env["CODEX_PROFILE"] == "A"
        assert (volumes["/root/.codex-profile"].volume.name, volumes["/root/.codex-profile-2"].volume.name) == (
            "factory-codex-a", "factory-codex-c")
        assert copies.instance_plan() == {"codex": [
            {"instance_id": "codex-personal", "display_name": "Personal", "home": "/root/.codex-profile-2"}]}
        assert logs[:2] == ["Codex Sign-in: Work · Sign-in 1", "Codex Sign-in: Personal · Sign-in 1"]
        copies.bind("sb-obj-1")
    assert [(row["sandbox"], row["bound"]) for row in h.service.status()] == [("sb-1", True), ("sb-1", True)]


def test_a_partial_rebuild_gives_back_every_lease_the_cli_had_received(h, prefixes, monkeypatch):
    work = _codex(h, "Work", "work@example.test")
    personal = _codex(h, "Personal", "personal@example.test")
    released = []

    def wrong_volume_on_the_second_lease(answer):
        answer["providers"][1]["volume_id"] = "not-the-volume-the-backend-named"
        return answer

    _backend(h, monkeypatch, reply=wrong_volume_on_the_second_lease, released=released)
    request = SimpleNamespace(profile=None, sign_ins={"codex": [work, personal]})
    with pytest.raises(RuntimeError, match="different Modal workspace"):
        with working_copies_for_launch(CONFIG, request, None, {}, {}, {"instance_name": "sb-1", "app_name": "repo"},
                                       lambda line: None, in_process=False):
            pass
    assert len(released) == 2  # both leases the CLI had taken, the primary and the second account
    assert h.service.status() == []


def test_a_refused_account_on_the_cli_path_stops_before_anything_is_staged(h, prefixes, monkeypatch):
    accounts = [_codex(h, name, f"{name.lower()}@example.test") for name in ("Work", "Personal", "Third")]
    _backend(h, monkeypatch)
    request = SimpleNamespace(profile=None, sign_ins={"codex": accounts})
    with pytest.raises(SelectedAccountUnavailable) as stopped:
        with working_copies_for_launch(CONFIG, request, None, {}, {}, {"instance_name": "sb-1", "app_name": "repo"},
                                       lambda line: None, in_process=False):
            pass
    assert (stopped.value.account_name, stopped.value.reason) == ("Third", "all_slots_in_use")
    assert h.service.status() == []
    assert h.lease_rows() == 0
    assert all(not volume.files for volume in h.modal.volumes.values())


def test_the_transport_turns_a_refused_account_into_the_same_stop(monkeypatch):
    refusal = {"detail": {"code": "sign_in_unavailable", "message": "The selected Codex account Third is unavailable "
                          "(all_slots_in_use).", "provider": "codex", "account_id": "acc-3", "account_name": "Third",
                          "reason": "all_slots_in_use"}}
    monkeypatch.setattr(httpx, "post", lambda *args, **kwargs: FakeResponse(409, refusal))
    with pytest.raises(SelectedAccountUnavailable) as stopped:
        FactoryBackendTransport(CONFIG).launch({"sandbox_name": "sb-1", "app_name": "repo", "sign_ins": {}})
    assert (stopped.value.provider, stopped.value.account_id, stopped.value.account_name, stopped.value.reason) == (
        "codex", "acc-3", "Third", "all_slots_in_use")


def test_any_other_conflict_stays_the_generic_coordination_error(monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *args, **kwargs: FakeResponse(409, {"detail": "Sign-in is busy"}))
    with pytest.raises(RuntimeError, match="could not be confirmed"):
        FactoryBackendTransport(CONFIG).launch({"sandbox_name": "sb-1", "app_name": "repo", "sign_ins": {}})


def test_the_wire_carries_automatic_and_account_lists_as_json(monkeypatch):
    sent = []
    monkeypatch.setattr(httpx, "post", lambda url, **kwargs: sent.append(kwargs["json"]) or FakeResponse(200, {"providers": []}))
    assert _wire({"codex": None, "claude": "sign-in-9", "antigravity": ("acc-1", "acc-2")}) == {
        "codex": "automatic", "claude": "sign-in-9", "antigravity": ["acc-1", "acc-2"]}
    FactoryBackendTransport(CONFIG).launch({"sign_ins": _wire({"codex": ("acc-1",)})})
    assert sent == [{"sign_ins": {"codex": ["acc-1"]}}]
