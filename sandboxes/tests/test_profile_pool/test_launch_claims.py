"""A launching sandbox's Sandbox Claims: claimed on enter, given back on failure, bound on success."""

import base64
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
import httpx
import pytest

from profile_pool_support import ABSENT, OWNER, MemoryBackend
from sandbox._launcher_secrets import LaunchSecrets
from sandbox.apps._store import FactoryStateStore, set_default_store
from sandbox.core import LaunchRequest
from sandbox.launcher import SandboxLauncher
from sandbox.profile_pool import sandbox_claims
from sandbox.profile_pool import _launch
from sandbox.profile_pool._launch import HttpTransport, LocalTransport, default_transport
from sandbox.web import create_app

TAGS = {"instance_name": "new-sandbox", "app_name": "repo"}
CODEX, CLAUDE = "/root/.codex-profile", "/root/.claude-profile"
MODAL_MAX_SANDBOX_TAGS = 10


@pytest.fixture
def both(tmp_path, monkeypatch):
    """Codex and Claude Profile Pools over one store and one in-memory backend."""
    monkeypatch.setenv("CODEX_PROFILE_VOLUME_PREFIX", "profiles")
    monkeypatch.setenv("CLAUDE_PROFILE_VOLUME_PREFIX", "claude-profiles")
    backend, store = MemoryBackend(), FactoryStateStore(tmp_path)
    store.profile_backend = backend
    for provider in ("codex", "claude"):
        store.profile_pool(provider).status({})  # creates each pool's volumes
    return SimpleNamespace(
        store=store, backend=backend, log=[],
        config={"CODEX_PROFILE_VOLUME_PREFIX": "profiles", "CLAUDE_PROFILE_VOLUME_PREFIX": "claude-profiles"},
        owner=lambda provider, label="A": backend.volumes[("one", "dev", f"{'profiles' if provider == 'codex' else 'claude-profiles'}-{label.lower()}")].files.get(OWNER),
    )


def local(store, transport=LocalTransport):
    return lambda adapter, config: transport(store.profile_pool(adapter.name))


def claims(both, *, config=None, transport_for=None, enabled=True, env=None, volumes=None, tags=None, testing=False):
    return sandbox_claims(
        both.config if config is None else config, SimpleNamespace(testing=testing, profile="one"), "one",
        {} if env is None else env, {} if volumes is None else volumes, dict(TAGS) if tags is None else tags,
        both.log.append, enabled=enabled, backend=both.backend, transport_for=transport_for or local(both.store),
    )


def owner_of(both, provider):
    raw = both.owner(provider)
    return json.loads(raw) if raw else None


# -- the happy path --------------------------------------------------------------------------------------------
def test_claims_mount_only_the_claimed_volumes_and_bind_the_created_sandbox(both):
    env, volumes, tags = {}, {}, dict(TAGS)
    with claims(both, env=env, volumes=volumes, tags=tags) as held:
        held.bind("sb-1")
    assert (env["CODEX_PROFILE"], env["CODEX_HOME"], env["CLAUDE_PROFILE"], env["CLAUDE_CONFIG_DIR"]) == (
        "A", CODEX, "A", CLAUDE)
    assert set(volumes) == {CODEX, CLAUDE}
    assert tags["codex_attempt"] == tags["claude_attempt"] == "new-sandbox"
    assert both.backend.volumes[("one", "dev", "profiles-a")].mounts == [{"sub_path": "/codex-home"}]
    assert both.backend.volumes[("one", "dev", "claude-profiles-a")].mounts == [{"sub_path": "/claude-home"}]
    for provider in ("codex", "claude"):
        assert owner_of(both, provider) == {"name": "new-sandbox", "app": "repo", "id": "sb-1"}
    assert "Codex profile: A" in both.log and "Claude profile: A" in both.log


def test_a_testing_mode_launch_claims_the_production_pool(both):
    volumes = {}
    with claims(both, volumes=volumes, testing=True) as held:
        held.bind("sb-1")
    assert {key[2] for key in both.backend.volumes} == {f"{prefix}-{label}" for prefix in ("profiles", "claude-profiles")
                                                        for label in "abc"}
    for provider in ("codex", "claude"):
        assert owner_of(both, provider) == {"name": "new-sandbox", "app": "repo", "id": "sb-1"}
    assert both.backend.volumes[("one", "dev", "claude-profiles-a")].mounts == [{"sub_path": "/claude-home"}]


def test_a_launch_attaches_a_free_profile_when_another_is_being_logged_in(both):
    both.store.profile_pool("codex").begin_login({}, "A")
    volumes = {}
    with claims(both, volumes=volumes) as held:
        held.bind("sb-1")
    assert json.loads(both.backend.volumes[("one", "dev", "profiles-c")].files[OWNER])["id"] == "sb-1"
    assert OWNER not in both.backend.volumes[("one", "dev", "profiles-a")].files


def test_launches_that_are_not_t3_claim_nothing(both):
    env, volumes = {}, {}
    with claims(both, enabled=False, env=env, volumes=volumes) as held:
        held.bind("sb-1")
    assert env == {} and volumes == {} and both.log == []


def test_a_provider_without_a_configured_pool_claims_nothing(both):
    env = {}
    with claims(both, config={"CODEX_PROFILE_VOLUME_PREFIX": "profiles"}, env=env) as held:
        held.bind("sb-1")
    assert "Claude profile: none (manual sign-in)" in both.log
    assert "CLAUDE_PROFILE" not in env and owner_of(both, "claude") is None


# -- giving claims back --------------------------------------------------------------------------------------------
def test_a_failed_launch_gives_every_claim_back(both):
    both.backend.sandboxes["new-sandbox"] = ABSENT
    with pytest.raises(RuntimeError, match="scheduling failed"):
        with claims(both):
            raise RuntimeError("scheduling failed")
    assert owner_of(both, "codex") is None and owner_of(both, "claude") is None
    assert "Released Codex profile A: the sandbox was never created." in both.log
    assert "Released Claude profile A: the sandbox was never created." in both.log


def test_a_claim_is_kept_when_the_sandbox_was_created_anyway(both):
    with pytest.raises(RuntimeError):
        with claims(both):
            raise RuntimeError("lost the response")
    assert owner_of(both, "codex")["name"] == "new-sandbox"
    assert "Kept the Codex profile A claim (in_use)" in "\n".join(both.log)


def test_nothing_is_given_back_once_the_sandbox_is_bound(both):
    both.backend.sandboxes["new-sandbox"] = ABSENT
    with pytest.raises(RuntimeError, match="after creation"):
        with claims(both) as held:
            held.bind("sb-1")
            raise RuntimeError("failed after creation")
    assert owner_of(both, "codex")["id"] == "sb-1"


def test_codex_is_given_back_when_the_claude_claim_is_refused(both):
    both.backend.sandboxes["new-sandbox"] = ABSENT
    with pytest.raises(ValueError, match="prefix differs"):
        with claims(both, config={**both.config, "CLAUDE_PROFILE_VOLUME_PREFIX": "other-pool"}):
            pytest.fail("entered with a refused claim")
    assert owner_of(both, "codex") is None


class Tampered(LocalTransport):
    override: dict = {}

    def reserve(self, *args):
        selected = super().reserve(*args)
        return {**selected, **self.override}


@pytest.mark.parametrize("override, message", [
    ({"volume_id": "vo-other"}, "different Modal workspace"),
    ({"prefix": "other-pool"}, "prefix differs"),
], ids=["another-workspace", "another-prefix"])
def test_a_selection_that_cannot_be_trusted_is_refused_and_given_back(both, override, message):
    both.backend.sandboxes["new-sandbox"] = ABSENT
    tampered = type("Tampered", (Tampered,), {"override": override})
    with pytest.raises(RuntimeError, match=message):
        with claims(both, transport_for=local(both.store, tampered)):
            pytest.fail("entered with an untrusted selection")
    assert owner_of(both, "codex") is None


class Broken(LocalTransport):
    def bind(self, *args):
        raise OSError("pool unreachable")

    def release(self, *args):
        raise OSError("pool unreachable")


def test_a_failed_bind_is_logged_and_the_launch_continues(both):
    with claims(both, transport_for=local(both.store, Broken)) as held:
        held.bind("sb-1")
    assert "Could not save Codex owner ID. The pending reservation can be reconciled by name." in both.log
    assert owner_of(both, "codex")["id"] is None  # still reconcilable by name


def test_rollback_never_raises_when_the_pool_cannot_be_reached(both):
    with pytest.raises(RuntimeError, match="boom"):
        with claims(both, transport_for=local(both.store, Broken)):
            raise RuntimeError("boom")
    assert "Kept the Codex profile A claim (unknown)" in "\n".join(both.log)


# -- transports ----------------------------------------------------------------------------------------------------
@pytest.fixture
def http(both, monkeypatch):
    """The Factory Backend's real routes behind the CLI's HTTP transport."""
    set_default_store(both.store)
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "password")
    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
    calls = []
    with TestClient(create_app()) as client:
        client.headers["Authorization"] = "Basic " + base64.b64encode(b"operator:password").decode()

        class Wire:
            HTTPError = httpx.HTTPError

            def post(self, url, **kwargs):
                calls.append(url)
                path = url.removeprefix("https://factory.example")
                return client.post(path, json=kwargs["json"])

        monkeypatch.setattr(_launch, "httpx", Wire())
        monkeypatch.setattr(_launch.modal, "is_local", lambda: True)
        both.calls = calls
        both.config.update({"MODAL_SANDBOX_ENDPOINT_URL": "https://factory.example",
                            "WEB_UI_USERNAME": "operator", "WEB_UI_PASSWORD": "password"})
        yield both
    set_default_store(None)


def over_http(both):
    return lambda adapter, config: HttpTransport(adapter, config)


def test_a_cli_launch_claims_binds_and_rolls_back_over_http(http):
    both = http
    env, volumes = {}, {}
    with claims(both, transport_for=over_http(both), env=env, volumes=volumes) as held:
        held.bind("sb-1")
    assert set(volumes) == {CODEX, CLAUDE}
    assert owner_of(both, "codex")["id"] == owner_of(both, "claude")["id"] == "sb-1"
    assert [url.rsplit("/", 1)[1] for url in both.calls] == ["reserve", "reserve", "bind", "bind"]

    both.backend.sandboxes["second"] = ABSENT
    with pytest.raises(RuntimeError, match="scheduling failed"):
        with claims(both, transport_for=over_http(both), tags={"instance_name": "second", "app_name": "repo"}):
            raise RuntimeError("scheduling failed")
    assert "Released Codex profile C: the sandbox was never created." in both.log
    assert OWNER not in both.backend.volumes[("one", "dev", "profiles-c")].files


def test_an_old_backend_without_bind_and_release_is_tolerated(http, monkeypatch):
    both = http
    real_post = _launch.httpx.post

    def old_backend(url, **kwargs):
        if url.endswith(("/bind", "/release")):
            return httpx.Response(404, request=httpx.Request("POST", url))
        return real_post(url, **kwargs)

    monkeypatch.setattr(_launch.httpx, "post", old_backend)
    with claims(both, transport_for=over_http(both)) as held:
        held.bind("sb-1")
    assert "Could not save Codex owner ID. The pending reservation can be reconciled by name." in both.log
    with pytest.raises(RuntimeError, match="boom"):
        with claims(both, transport_for=over_http(both), tags={"instance_name": "second", "app_name": "repo"}):
            raise RuntimeError("boom")
    assert "Kept the Codex profile C claim (unknown)" in "\n".join(both.log)


def test_an_unconfirmed_allocation_refuses_the_launch(http, monkeypatch):
    def down(url, **kwargs):
        raise httpx.ConnectError("unreachable")

    monkeypatch.setattr(_launch.httpx, "post", down)
    with pytest.raises(RuntimeError, match="refusing an uncoordinated attachment"):
        with claims(http, transport_for=over_http(http)):
            pytest.fail("entered with an unconfirmed allocation")


@pytest.mark.parametrize("config, message", [
    ({"MODAL_SANDBOX_ENDPOINT_URL": "https://factory.example"}, "WEB_UI credentials"),
    ({"MODAL_SANDBOX_ENDPOINT_URL": "http://factory.example", "WEB_UI_USERNAME": "u", "WEB_UI_PASSWORD": "p"}, "HTTPS"),
])
def test_the_cli_transport_demands_credentials_and_https(config, message):
    adapter = SimpleNamespace(title="Codex", name="codex")
    with pytest.raises(RuntimeError, match=message):
        HttpTransport(adapter, config)


def test_hosted_launches_use_the_local_pool_and_cli_launches_use_http(both, monkeypatch):
    set_default_store(both.store)
    adapter = both.store.profile_pool("codex").adapter
    try:
        monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
        with patch("sandbox.profile_pool._launch.httpx.post") as post:
            assert isinstance(default_transport(adapter, {}), LocalTransport)
        post.assert_not_called()
        monkeypatch.delenv("FACTORY_BACKEND_LOCAL")
        monkeypatch.setattr(_launch.modal, "is_local", lambda: True)
        assert isinstance(default_transport(adapter, {**both.config, "MODAL_SANDBOX_ENDPOINT_URL": "https://f.example",
                                                       "WEB_UI_USERNAME": "u", "WEB_UI_PASSWORD": "p"}), HttpTransport)
    finally:
        set_default_store(None)


# -- through the launcher --------------------------------------------------------------------------------------------
def launcher(both, tmp_path):
    return SandboxLauncher(
        repo_root=tmp_path, build_image_fn=MagicMock(), load_pubkey_fn=lambda: "test-key", resolve_provenance_fn=lambda _: {},
        sandbox_claims_fn=lambda *args, **kwargs: sandbox_claims(
            *args, backend=both.backend, transport_for=local(both.store), **kwargs),
    )


@pytest.fixture
def launching(both, monkeypatch):
    monkeypatch.setattr("modal.App.lookup", MagicMock())
    monkeypatch.setattr("sandbox.launcher.resolve_factory_credentials", lambda **kw: MagicMock(gh_token=None, extra_env={}))
    monkeypatch.setattr("sandbox._launcher_secrets.build_sandbox_secrets", lambda _, **kwargs: LaunchSecrets(env={}, secrets=[]))
    return both


def test_a_launcher_whose_sandbox_cannot_be_created_gives_every_claim_back(launching, tmp_path, monkeypatch):
    launching.backend.default_liveness = ABSENT
    monkeypatch.setattr("modal.Sandbox.create", MagicMock(side_effect=RuntimeError("scheduling failed")))
    with pytest.raises(RuntimeError, match="scheduling failed"):
        launcher(launching, tmp_path).launch(LaunchRequest(name="box"))
    assert owner_of(launching, "codex") is None and owner_of(launching, "claude") is None


def test_a_launcher_that_creates_its_sandbox_binds_it_within_modals_tag_limit(launching, tmp_path, monkeypatch):
    sandbox = MagicMock(object_id="sb-1")
    sandbox.poll.return_value = None
    sandbox.tunnels.return_value = {}
    create = MagicMock(return_value=sandbox)
    monkeypatch.setattr("modal.Sandbox.create", create)

    running = launcher(launching, tmp_path).launch(LaunchRequest(name="box"))

    for provider in ("codex", "claude"):
        assert owner_of(launching, provider) == {"name": running.sandbox_name, "app": running.app_name, "id": "sb-1"}
    tags = create.call_args.kwargs["tags"]
    assert {"codex_attempt", "claude_attempt"} <= tags.keys()
    assert len(tags) <= MODAL_MAX_SANDBOX_TAGS, sorted(tags)


@pytest.mark.parametrize("provider", ["codex", "claude"])
def test_every_claim_endpoint_needs_the_operator_login_and_refuses_what_the_pool_refuses(both, monkeypatch, provider):
    set_default_store(both.store)
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "password")
    base = f"/api/{provider}-admin/sandbox"
    bodies = {
        "reserve": {"name": "x", "app": "repo", "expected_prefix": both.config[f"{provider.upper()}_PROFILE_VOLUME_PREFIX"]},
        "bind": {"label": "A", "name": "x", "app": "repo", "sandbox_id": "sb"},
        "release": {"label": "A", "name": "x"},
    }
    try:
        with TestClient(create_app()) as client:
            for action, body in bodies.items():
                assert client.post(f"{base}/{action}", json=body).status_code == 401
            client.headers["Authorization"] = "Basic " + base64.b64encode(b"operator:password").decode()
            assert client.post(f"{base}/reserve", json=bodies["reserve"]).json()["label"] == "A"
            assert client.post(f"{base}/bind", json=bodies["bind"]).json() == {"bound": True}
            assert client.post(f"{base}/release", json=bodies["release"]).json() == {"result": "in_use"}
            assert client.post(f"{base}/bind", json={**bodies["bind"], "label": "B"}).status_code == 409
            assert client.post(f"{base}/release", json={**bodies["release"], "label": "B"}).status_code == 409
    finally:
        set_default_store(None)
