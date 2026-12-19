"""Project bundle delivery (ADR 0208): the Factory Host decrypts a repository's bundle for its own sandbox.

The Factory Host and the sandbox run in this one process. The host branch (FACTORY_BACKEND_LOCAL=1) is switched on
only while the host answers a request or reads its own store; everywhere else the process is a sandbox. Ciphertext
comes from the real ``sops`` command, and the sandbox's HTTP calls reach the real routes through the TestClient.
"""

from __future__ import annotations

import base64
from contextlib import contextmanager
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pyrage.x25519 import Identity

from sandbox import env_store, host_config
from sandbox.config_store import ConfigStoreError
from sandbox.env_store import fetch_vault_env_bundle, fetch_vault_git_identity
from sandbox.env_store_push import run_sops_encrypt
from sandbox.factory_db import FactoryDatabase
from sandbox.projects import _record_routes, _record_store
from sandbox.projects._record_store import ProjectRecordStore
from sandbox.projects._remote_store import RemoteProjectRecordStore
from sandbox.sandbox_credentials import _store as credential_store
from sandbox.sandbox_credentials._models import SandboxCredentialScope
from sandbox.web import create_app
from scripts.pull_repo_env import pull_repo_env

pytestmark = [pytest.mark.skipif(shutil.which("sops") is None, reason="the sops command is not installed"), pytest.mark.slow_sandbox]

SANDBOX = {"Authorization": "Bearer sandbox-token"}
OTHER = {"Authorization": "Bearer other-token"}
SCRATCH = {"Authorization": "Bearer scratch-token"}
DASHBOARD = ("operator", "private-password")
ENV_MAP = "default.env = .env\nweb.env = apps/web/.env\n"
GIT_ENV = "GIT_AUTHOR_NAME='Fake Author'\nGIT_AUTHOR_EMAIL='author@example.test'\n"


class _Credentials:
    """Sandbox credentials: this repository, another repository, and one without Project Record access."""

    scopes = {
        "sandbox-token": SandboxCredentialScope("cred-my-app", "sFactory0/my-app", frozenset({"project-records"})),
        "other-token": SandboxCredentialScope("cred-other-app", "sFactory0/other-app", frozenset({"project-records"})),
        "scratch-token": SandboxCredentialScope("cred-scratch", "sFactory0/my-app", frozenset()),
    }

    def verify(self, token: str):
        return self.scopes.get(token)


class Factory:
    """One Factory Host served in this process: its Project Store, its configuration-store key and its routes."""

    def __init__(self, monkeypatch, tmp_path: Path, http: TestClient):
        self.monkeypatch = monkeypatch
        self.tmp_path = tmp_path
        self.http = http
        self.identity = Identity.generate()
        self.records = ProjectRecordStore(FactoryDatabase(tmp_path / "factory.db"))
        self.calls: list[tuple[str, str]] = []  # every request a sandbox sent to the Factory API
        monkeypatch.setattr(_record_routes, "_store", lambda: self.records)
        monkeypatch.setattr(_record_store, "default_project_record_store", lambda: self.records)
        monkeypatch.setattr(host_config, "age_private_key", lambda: str(self.identity))
        monkeypatch.setattr(host_config, "github_org", lambda: "example-org")
        monkeypatch.setattr(host_config, "github_token", lambda: None)
        monkeypatch.setattr(credential_store, "default_sandbox_credential_store", _Credentials)

    @contextmanager
    def as_host(self):
        """Run the block as the Factory Host: the host branch decrypts with the host key and reads the host store."""
        self.monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
        try:
            yield
        finally:
            self.monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)

    def answer(self, method: str, path: str, **kwargs):
        """The Factory Host's response to one HTTP request."""
        with self.as_host():
            return self.http.request(method, path, **kwargs)

    def wire(self, store: RemoteProjectRecordStore, method: str, url: str, payload):
        """Carry one sandbox request to the Factory Host as ``RemoteProjectRecordStore`` sends it over HTTP."""
        path = url[len(store.endpoint):]
        self.calls.append((method, path))
        response = self.answer(method, path, headers={"Authorization": f"Bearer {store.token}"}, json=payload)
        return response.status_code, response.json() if response.content else {}

    def seed(self, repository: str, files: dict[str, str], env_map: str | None = None) -> None:
        """Store each file as SOPS ciphertext to the host key, as push-repo-env does, and a plaintext env.map."""
        recipient = str(self.identity.to_public())
        for name, text in files.items():
            source = self.tmp_path / f"{repository}-{name}"
            source.write_text(text, encoding="utf-8")
            target = self.tmp_path / f"{repository}-{name}.sops"
            run_sops_encrypt(source, target, recipient)
            self.records.upsert(f"env/{repository}/{name}", target.read_bytes(), "seed")
        if env_map is not None:
            self.records.upsert(f"env/{repository}/env.map", env_map.encode("utf-8"), "seed")


def _decoded(files: dict[str, str]) -> dict[str, str]:
    return {name: base64.b64decode(value).decode("utf-8") for name, value in files.items()}


def _checkout(path: Path) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    return path


def _git_config(repo: Path, key: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), "config", "--local", key], capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


@pytest.fixture
def factory(monkeypatch, tmp_path):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private-password")
    monkeypatch.delenv("FACTORY_MAINTENANCE_TRACKING", raising=False)
    with TestClient(create_app()) as http:
        yield Factory(monkeypatch, tmp_path, http)


@pytest.fixture
def sandbox(factory, monkeypatch, tmp_path):
    """This process as a Development Sandbox: no age key, its repository's Factory API token, HTTP to the host."""
    for name in ("FACTORY_BACKEND_LOCAL", "AGE_PRIVATE_KEY", "SOPS_AGE_KEY", "SOPS_AGE_KEY_FILE", "STAGING_AGE_PRIVATE_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FACTORY_API_URL", "http://factory.test")
    monkeypatch.setenv("FACTORY_API_TOKEN", "sandbox-token")
    monkeypatch.setattr(env_store, "DEFAULT_KEY_FILE", tmp_path / "no-such-directory" / "keys.txt")
    monkeypatch.setattr(
        RemoteProjectRecordStore,
        "_http_request",
        lambda store, method, url, payload: factory.wire(store, method, url, payload),
    )
    return factory


# The route, as the Factory Host answers it.


def test_the_bundle_route_returns_the_callers_files_decrypted_on_the_host(factory):
    factory.seed("my-app", {"default.env": "DEFAULT=1\n", "web.env": "PORT=3000\n", "git.env": GIT_ENV}, env_map=ENV_MAP)

    response = factory.answer("GET", "/api/project-records/bundle", headers=SANDBOX)

    assert response.status_code == 200
    body = response.json()
    assert body["env_map_content"] == ENV_MAP
    assert body["mappings"] == [["default.env", ".env"], ["web.env", "apps/web/.env"]]
    assert _decoded(body["files"]) == {"default.env": "DEFAULT=1\n", "web.env": "PORT=3000\n"}
    assert body["git_identity"] == {"GIT_AUTHOR_NAME": "Fake Author", "GIT_AUTHOR_EMAIL": "author@example.test"}


def test_the_bundle_follows_the_credential_and_refuses_a_repository_named_in_the_request(factory):
    factory.seed("my-app", {"default.env": "MINE=1\n"})
    factory.seed("other-app", {"default.env": "THEIRS=1\n"})

    mine = factory.answer("GET", "/api/project-records/bundle", headers=SANDBOX).json()
    theirs = factory.answer("GET", "/api/project-records/bundle", headers=OTHER).json()
    refused = factory.answer(
        "GET", "/api/project-records/bundle", params={"repository": "other-app"}, headers=SANDBOX
    )

    assert _decoded(mine["files"]) == {"default.env": "MINE=1\n"}
    assert _decoded(theirs["files"]) == {"default.env": "THEIRS=1\n"}
    assert refused.status_code == 403
    assert "THEIRS" not in refused.text


@pytest.mark.parametrize("env_map", ["default.env = .env\nstaging.env = config/staging.env\n", None])
def test_the_bundle_route_never_returns_staging_env(factory, env_map):
    factory.seed(
        "my-app",
        {"default.env": "DEFAULT=1\n", "staging.env": "STAGING=SENTINEL-do-not-leak\n"},
        env_map=env_map,
    )

    response = factory.answer("GET", "/api/project-records/bundle", headers=SANDBOX)

    assert response.status_code == 200
    body = response.json()
    assert [source for source, _ in body["mappings"]] == ["default.env"]
    assert list(_decoded(body["files"])) == ["default.env"]
    assert "SENTINEL-do-not-leak" not in response.text
    assert "staging" not in body["env_map_content"]


def test_the_bundle_route_needs_a_repository_scoped_credential(factory):
    factory.seed("my-app", {"default.env": "DEFAULT=1\n"})

    assert factory.answer("GET", "/api/project-records/bundle", headers=SCRATCH).status_code == 403
    assert factory.answer("GET", "/api/project-records/bundle", auth=DASHBOARD).status_code == 403


def test_the_bundle_route_answers_404_when_the_repository_has_no_bundle(factory):
    assert factory.answer("GET", "/api/project-records/bundle", headers=SANDBOX).status_code == 404


def test_the_bundle_route_answers_503_when_the_host_holds_no_key(factory, monkeypatch):
    factory.seed("my-app", {"default.env": "DEFAULT=1\n"})
    monkeypatch.setattr(host_config, "age_private_key", lambda: None)

    assert factory.answer("GET", "/api/project-records/bundle", headers=SANDBOX).status_code == 503


# A sandbox that holds no age key pulls through the route; a sandbox that holds one decrypts locally.


def test_a_sandbox_without_a_key_pulls_its_bundle_through_the_factory(sandbox, tmp_path):
    sandbox.seed("my-app", {"default.env": "DEFAULT=1\n", "web.env": "PORT=3000\n", "git.env": GIT_ENV}, env_map=ENV_MAP)
    checkout = _checkout(tmp_path / "my-app")

    pulled = pull_repo_env(repo_name="my-app", org_name="example-org", dest_file=checkout / ".env", gh_token="unused")

    assert pulled is True
    assert (checkout / ".env").read_text(encoding="utf-8") == "DEFAULT=1\n"
    assert (checkout / "apps" / "web" / ".env").read_text(encoding="utf-8") == "PORT=3000\n"
    assert _git_config(checkout, "user.name") == "Fake Author"
    assert _git_config(checkout, "user.email") == "author@example.test"
    assert ("GET", "/api/project-records/bundle?repository=my-app") in sandbox.calls
    assert not [path for _, path in sandbox.calls if path.startswith("/api/project-records/env/")]


@pytest.mark.parametrize("holds_key_via", ["environment", "key file"])
def test_a_sandbox_that_holds_a_key_decrypts_its_bundle_locally(sandbox, monkeypatch, tmp_path, holds_key_via):
    sandbox.seed("my-app", {"default.env": "DEFAULT=1\n"}, env_map="default.env = .env\n")
    if holds_key_via == "environment":
        monkeypatch.setenv("AGE_PRIVATE_KEY", str(sandbox.identity))
    else:
        keys = tmp_path / "keys.txt"
        keys.write_text(f"{sandbox.identity}\n", encoding="utf-8")
        monkeypatch.setattr(env_store, "DEFAULT_KEY_FILE", keys)
    checkout = _checkout(tmp_path / "my-app")

    pulled = pull_repo_env(repo_name="my-app", org_name="example-org", dest_file=checkout / ".env", gh_token="unused")

    assert pulled is True
    assert (checkout / ".env").read_text(encoding="utf-8") == "DEFAULT=1\n"
    assert not [path for _, path in sandbox.calls if "/bundle" in path]
    assert ("GET", "/api/project-records/env/my-app/default.env") in sandbox.calls


def test_a_sandbox_cannot_pull_another_repositorys_bundle(sandbox, tmp_path):
    sandbox.seed("other-app", {"default.env": "OTHER=1\n"})
    checkout = _checkout(tmp_path / "my-app")

    with pytest.raises(ConfigStoreError, match="403"):
        pull_repo_env(repo_name="other-app", org_name="example-org", dest_file=checkout / ".env", gh_token="unused")
    assert not (checkout / ".env").exists()


def test_a_sandbox_without_a_bundle_receives_none(sandbox):
    assert fetch_vault_env_bundle("my-app") is None
    assert fetch_vault_git_identity("my-app") is None


def test_the_bundle_a_sandbox_receives_is_the_bundle_the_host_decrypts(sandbox):
    sandbox.seed("my-app", {"default.env": "DEFAULT=1\n", "web.env": "PORT=3000\n"}, env_map=ENV_MAP)

    with sandbox.as_host():
        expected = fetch_vault_env_bundle("my-app")

    assert expected["files"] == {"default.env": "DEFAULT=1\n", "web.env": "PORT=3000\n"}
    assert fetch_vault_env_bundle("my-app") == expected
