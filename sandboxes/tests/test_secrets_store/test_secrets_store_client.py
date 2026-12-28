"""The Factory Backend's Secrets Store client, bundle conversion and text-only parsing (ADR 0241)."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import httpx
import pytest

from sandbox import secrets_store
from sandbox.config import parse_env_file
from sandbox.secrets_store import _bundle, _envtext
from sandbox.secrets_store._client import SecretsStoreClient, SecretsStoreError, StoreSettings, enabled, settings_from_env

pytestmark = pytest.mark.slow_sandbox


def _client(handler) -> SecretsStoreClient:
    settings = StoreSettings(url="http://store.test", token="bundle-token")
    return SecretsStoreClient(settings, transport=httpx.MockTransport(handler))


def test_the_text_parser_agrees_with_the_factory_parser_on_multi_line_text() -> None:
    samples = ["A=1\nB=two\n", "# note\n\nexport C=3\n", "D='quoted value'\nE=\"double\"\n", "F=with=equals\nG=\n"]
    for text in samples:
        assert _envtext.parse(text) == parse_env_file(text), text


def test_the_text_parser_never_reads_a_host_file_named_by_a_sandbox_written_line(tmp_path: Path) -> None:
    host_file = tmp_path / "factory.env"
    host_file.write_text("FACTORY_SECRET=host-only\n", encoding="utf-8")

    assert _envtext.parse(str(host_file)) == {}


def test_store_mode_is_off_until_the_cutover_flag_is_set() -> None:
    assert enabled({}) is False
    assert enabled({"SECRETS_STORE_ENABLED": "0"}) is False
    assert enabled({"SECRETS_STORE_ENABLED": "yes"}) is True


def test_settings_default_to_the_bridge_store_and_keep_the_token_out_of_the_url() -> None:
    settings = settings_from_env({"SECRETS_STORE_TOKEN": "t"})
    assert settings.url == "http://172.24.0.1:8790"
    assert settings.token == "t"


def test_bundle_request_carries_the_token_and_the_encoded_repository_path() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json={"env": {"default.env": "A=1\n"}, "map": {}, "file": {}, "prompt": {}, "script": {}})

    bundle = _client(handler).bundle("acme/app")

    assert seen == {"path": "/internal/repositories/acme/app/bundle", "auth": "Bearer bundle-token"}
    assert bundle["env"] == {"default.env": "A=1\n"}


def test_a_refused_token_is_reported_and_names_no_secret() -> None:
    client = _client(lambda request: httpx.Response(401, json={"detail": "nope"}))
    with pytest.raises(SecretsStoreError) as refused:
        client.bundle("acme/app")
    assert refused.value.status == 401
    assert "bundle-token" not in str(refused.value)


def test_an_unreachable_store_is_a_clean_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(SecretsStoreError, match="not reachable"):
        _client(handler).bundle("acme/app")


def test_intake_sends_ciphertext_base64_and_returns_the_new_revision() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"revision": 3})

    revision = _client(handler).intake("acme/app", "env", "default.env", b"ciphertext", expected_revision=2, actor="sandbox")

    assert revision == 3
    assert seen["path"] == "/internal/repositories/acme/app/records/env/default.env"
    assert base64.b64decode(seen["body"]["ciphertext_b64"]) == b"ciphertext"
    assert seen["body"]["expected_revision"] == 2


def test_a_stale_intake_carries_the_current_revision() -> None:
    client = _client(lambda request: httpx.Response(409, json={"detail": "changed", "current_revision": 5}))
    with pytest.raises(SecretsStoreError) as stale:
        client.intake("acme/app", "env", "default.env", b"x", expected_revision=1, actor="sandbox")
    assert stale.value.status == 409 and stale.value.current_revision == 5


def test_the_repository_must_name_an_owner_and_a_repository() -> None:
    with pytest.raises(SecretsStoreError):
        _client(lambda request: httpx.Response(200, json={})).bundle("no-owner")


def test_launch_files_follow_the_env_map_and_drop_staging() -> None:
    store_bundle = {
        "env": {"default.env": "A=1\n", "staging.env": "S=2\n"},
        "map": {"env.map": "default.env=.env\nstaging.env=.staging\n"},
        "file": {"resource_plane_ssh": "-----BEGIN KEY-----\n"},
    }

    launched = _bundle.launch_files(store_bundle)

    assert launched is not None
    assert launched["mappings"] == [("default.env", ".env")]
    assert launched["files"] == {"default.env": "A=1\n"}
    assert "staging" not in launched["env_map_content"]


def test_a_repository_with_only_default_env_maps_it_to_dotenv() -> None:
    launched = _bundle.launch_files({"env": {"default.env": "A=1\n"}})
    assert launched is not None
    assert launched["env_map_content"] == "default.env=.env\n"
    assert launched["mappings"] == [("default.env", ".env")]
    assert launched["files"] == {"default.env": "A=1\n"}
    assert launched["prompts"] == {} and launched["scripts"] == {}


def test_prompts_and_scripts_alone_make_a_bundle() -> None:
    launched = _bundle.launch_files({"prompt": {"review": "Be terse."}, "script": {"seed.sh": "echo seed\n"}})
    assert launched == {"env_map_content": "", "mappings": [], "files": {}, "prompts": {"review": "Be terse."}, "scripts": {"seed.sh": "echo seed\n"}}


def test_an_empty_store_bundle_is_no_bundle() -> None:
    assert _bundle.is_empty({"env": {}, "map": {}, "file": {}, "prompt": {}, "script": {}})
    assert _bundle.launch_files({"env": {}, "map": {}, "file": {}}) is None


def test_git_identity_comes_from_git_env_when_present() -> None:
    identity = _bundle.git_identity({"env": {"git.env": "GIT_AUTHOR_NAME=Ada\nGIT_AUTHOR_EMAIL=ada@example.test\n"}})
    assert identity == {"GIT_AUTHOR_NAME": "Ada", "GIT_AUTHOR_EMAIL": "ada@example.test"}
    assert _bundle.git_identity({"env": {}}) is None


def test_env_readers_use_the_store_when_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.requested: list[str] = []

        def bundle(self, repository: str) -> dict[str, object]:
            self.requested.append(repository)
            return {
                "env": {"default.env": "TOKEN=from-store\n", "git.env": "GIT_AUTHOR_NAME=Ada\n", "staging.env": "S=2\n"},
                "map": {},
                "file": {},
            }

        def close(self) -> None:
            pass

    fake = FakeClient()
    monkeypatch.setenv("SECRETS_STORE_ENABLED", "1")
    monkeypatch.setattr(secrets_store, "open_client", lambda environ=None: fake)
    from sandbox import env_store

    assert env_store.fetch_vault_env_raw("app", org_name="acme", target_filename="default.env") == "TOKEN=from-store\n"
    assert env_store.fetch_vault_env("app", org_name="acme", target_filename="default.env") == {"TOKEN": "from-store"}
    assert env_store.fetch_vault_git_identity("app", org_name="acme", age_key="AGE-SECRET-KEY-X") == {"GIT_AUTHOR_NAME": "Ada"}
    bundle = env_store.fetch_vault_env_bundle("app", org_name="acme", age_key="AGE-SECRET-KEY-X")
    assert bundle is not None and bundle["mappings"] == [("default.env", ".env")]
    assert set(fake.requested) == {"acme/app"}
    with pytest.raises(ValueError):
        env_store.fetch_vault_env_raw("app", org_name="acme", target_filename="staging.env")
