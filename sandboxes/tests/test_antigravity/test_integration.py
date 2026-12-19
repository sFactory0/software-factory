"""The Antigravity launch: the one entry a sandbox reads, taken from this launch's own lease and from nothing else."""

import json

import pytest

from antigravity_support import REFRESH
from sandbox._launcher_secrets import build_sandbox_secrets, provider_env_from_leases
from sandbox.sign_ins import ProviderLeases
from shared.antigravity_client import ANTIGRAVITY_CLIENT_ID, ANTIGRAVITY_CLIENT_SECRET


@pytest.fixture
def leased(signs, ready_card):
    """The leases one launch holds: a shared lease on a ready Antigravity Sign-in named Personal."""
    _, sign_in_id = ready_card("Personal")
    lease = signs.lease("antigravity", consumer_kind="modal_sandbox", consumer_label="Sandbox", selection=sign_in_id, ttl_seconds=600)
    return ProviderLeases(order=("antigravity",), leases={"antigravity": [lease]})


def test_the_launch_env_carries_the_leased_sign_in_as_the_one_entry_the_sandbox_reads(leased):
    [entry] = json.loads(provider_env_from_leases(leased)["ANTIGRAVITY_TOKENS"])
    assert entry == {
        "instance_id": "antigravity", "name": "Personal", "token": REFRESH,
        "client_id": ANTIGRAVITY_CLIENT_ID, "client_secret": ANTIGRAVITY_CLIENT_SECRET,
    }


def test_a_launch_without_a_lease_carries_no_antigravity_sign_in():
    assert provider_env_from_leases(ProviderLeases()) == {}


def test_a_dotenv_token_never_reaches_a_sandbox(tmp_path, leased):
    dotenv = tmp_path / ".env"
    dotenv.write_text("ANTIGRAVITY_TOKENS=old-dotenv-token\n")

    assert "ANTIGRAVITY_TOKENS" not in build_sandbox_secrets(dotenv).env
    [entry] = json.loads(build_sandbox_secrets(dotenv, leases=leased).env["ANTIGRAVITY_TOKENS"])
    assert entry["token"] == REFRESH
