"""Shared Sign-in launch environment: built only from the launch's own leases (ADR 0204)."""

import json

from antigravity_support import REFRESH
from sandbox._launcher_secrets import provider_env_from_leases, provider_launch_env
from sandbox.sign_ins import ProviderLeases
from shared.antigravity_client import ANTIGRAVITY_CLIENT_ID, ANTIGRAVITY_CLIENT_SECRET

OPENCODE_KEY = "sk-shared-launch-key-0001"


def _lease(signs, provider, files, name):
    card = signs.create_account(provider, name)
    sign_in_id = card["sign_ins"][0]["id"]
    signs.set_credentials(sign_in_id, files)
    return signs.lease(provider, consumer_kind="modal_sandbox", consumer_label="Sandbox", selection=sign_in_id,
                       ttl_seconds=600)


def test_shared_leases_fill_the_env_and_exclusive_leases_never_do(signs, ready_card):
    _, sign_in_id = ready_card("Personal")
    antigravity = signs.lease("antigravity", consumer_kind="modal_sandbox", consumer_label="Sandbox",
                              selection=sign_in_id, ttl_seconds=600)
    opencode = _lease(signs, "opencode", {"key": OPENCODE_KEY.encode("utf-8")}, "OpenCode")
    codex = _lease(signs, "codex", {"auth.json": b'{"tokens":{"access_token":"synthetic"}}'}, "Codex")
    leases = ProviderLeases(order=("codex", "antigravity", "opencode"),
                            leases={"codex": codex, "antigravity": antigravity, "opencode": opencode})
    try:
        env = provider_env_from_leases(leases)
        [entry] = json.loads(env["ANTIGRAVITY_TOKENS"])
        assert entry == {
            "name": "Personal", "token": REFRESH,
            "client_id": ANTIGRAVITY_CLIENT_ID, "client_secret": ANTIGRAVITY_CLIENT_SECRET,
        }
        assert env["OPENCODE_GO_API_KEY"] == OPENCODE_KEY
        assert set(env) == {"ANTIGRAVITY_TOKENS", "OPENCODE_GO_API_KEY"}
        assert provider_env_from_leases(ProviderLeases(leases={"codex": codex})) == {}
    finally:
        leases.release_all()


def test_provider_only_launch_env_carries_the_leased_antigravity_entry_and_not_operator_settings(
        tmp_path, signs, ready_card):
    _, sign_in_id = ready_card("Personal")
    lease = signs.lease("antigravity", consumer_kind="openshell_sandbox", consumer_label="Sandbox",
                        selection=sign_in_id, ttl_seconds=600)
    dotenv = tmp_path / ".env"
    dotenv.write_text("GH_TOKEN=operator-token\nANTIGRAVITY_TOKENS=old-dotenv-token\nOPENCODE_GO_API_KEY=old-dotenv-key\n")
    try:
        env = provider_launch_env(dotenv, leases=ProviderLeases(leases={"antigravity": lease}), provider_only=True)
    finally:
        lease.release()

    assert set(env) == {"ANTIGRAVITY_TOKENS", "ANTIGRAVITY_CLIENT_ID", "ANTIGRAVITY_CLIENT_SECRET"}
    [entry] = json.loads(env["ANTIGRAVITY_TOKENS"])
    assert entry["token"] == REFRESH and env["ANTIGRAVITY_CLIENT_ID"] == ANTIGRAVITY_CLIENT_ID
    assert env["ANTIGRAVITY_CLIENT_SECRET"] == ANTIGRAVITY_CLIENT_SECRET


def test_a_launch_without_leases_ignores_provider_values_in_dotenv_and_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCODE_GO_API_KEY", OPENCODE_KEY)
    monkeypatch.setenv("ANTIGRAVITY_TOKENS", '[{"name":"Env","token":"env-token"}]')
    dotenv = tmp_path / ".env"
    dotenv.write_text("OPENCODE_GO_API_KEY=old-dotenv-key\nANTIGRAVITY_TOKENS=old-dotenv-token\nGH_TOKEN=github-token\n")

    env = provider_launch_env(dotenv)

    assert env == {"GH_TOKEN": "github-token"}
