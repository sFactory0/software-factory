"""The Factory API credential a Modal Development Sandbox launch carries (contract section 1).

Every launch and snapshot resume mints one credential through its backend launch path. A non-admin repository
launch carries project-records, agent-feedback, and factory-test-user (ADR 0234); a non-admin standalone launch carries
agent-feedback and factory-test-user. An Admin Sandbox launch carries project-records and agent-feedback (or
agent-feedback alone when standalone) and never factory-test-user. The token reaches the sandbox only through the
launch environment or Modal Secret. A refused mint launches the sandbox without the variables and warns; it never
fails the launch.
"""

from __future__ import annotations

import base64
import json
import urllib.error
from unittest.mock import MagicMock

import pytest

from sandbox.core import LaunchRequest
from sandbox.launcher import SandboxLauncher
from sandbox.sandbox_credentials import _launch as credential_launch

pytestmark = pytest.mark.slow_sandbox

ENDPOINT = "https://api.factory.test"
REPOSITORY = "example-org/my-app"
OPERATOR_AUTH = "Basic " + base64.b64encode(b"operator:private-password").decode("ascii")
TOKEN = "cred-1.feedback-secret-value"
REPOSITORY_BODY = {"repository": REPOSITORY, "actions": ["project-records", "agent-feedback", "factory-test-user"]}
STANDALONE_BODY = {"repository": None, "actions": ["agent-feedback", "factory-test-user"]}
ADMIN_REPOSITORY_BODY = {"repository": REPOSITORY, "actions": ["project-records", "agent-feedback"]}
ADMIN_STANDALONE_BODY = {"repository": None, "actions": ["agent-feedback"]}
SNAPSHOT_CONFIG = {
    "vm": False, "memory": None, "modal": False, "sops": False, "react_native": False, "metro_port": 9000,
    "no_cloudflare": True, "xfce": False, "xfce_port": 6080, "xfce_password": None, "testing": False,
    "repo": None, "github_branch": None,
}
SNAPSHOT_RECORDS = {
    "repository": {"repository": "my-app", "repository_owner": "example-org", "launch_config": SNAPSHOT_CONFIG},
    "standalone": {"launch_config": SNAPSHOT_CONFIG},
}


class _Reply:
    """What urlopen() returns: a context manager whose read() gives the response body."""

    def __init__(self, body: bytes) -> None:
        self._body = body

    def __enter__(self) -> _Reply:
        return self

    def __exit__(self, *exc_info: object) -> None:
        return None

    def read(self) -> bytes:
        return self._body


class FactoryApi:
    """A scripted Factory Backend for POST /api/sandbox-credentials that records every request it receives."""

    def __init__(self) -> None:
        self.failure: BaseException | None = None
        self.posts: list[tuple[str, str | None, object]] = []

    def urlopen(self, request, timeout=None):
        self.posts.append((request.full_url, request.get_header("Authorization"), json.loads(request.data)))
        if self.failure is not None:
            raise self.failure
        return _Reply(json.dumps({"id": "cred-1", "credential": TOKEN}).encode("utf-8"))

    def bodies(self) -> list[object]:
        return [body for _, _, body in self.posts]


class FeedbackStore:
    """A scripted SandboxCredentialStore for a Factory Host: records each issue() call."""

    def __init__(self, failure: BaseException | None = None) -> None:
        self.failure = failure
        self.issued: list[tuple[object, tuple[str, ...]]] = []

    def issue(self, repository, actions=("project-records",)):
        self.issued.append((repository, tuple(actions)))
        if self.failure is not None:
            raise self.failure
        return "cred-1", "feedback-secret-value"


@pytest.fixture
def factory_api(monkeypatch):
    """A workstation that reaches the Factory Backend over HTTP with the operator login."""
    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
    monkeypatch.setenv("MODAL_SANDBOX_ENDPOINT_URL", ENDPOINT)
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private-password")
    monkeypatch.setenv("GH_TOKEN", "github-test-token")
    monkeypatch.setenv("GH_ORG_NAME", "example-org")
    api = FactoryApi()
    monkeypatch.setattr("urllib.request.urlopen", api.urlopen)
    return api


@pytest.fixture
def modal(monkeypatch):
    """Modal's App, Image, Secret and Sandbox seams. Secret.from_dict keeps the dict so the delivered values can be read."""
    sandbox = MagicMock(object_id="sb-feedback-1")
    sandbox.poll.return_value = None
    sandbox.tunnels.return_value = {}
    create = MagicMock(return_value=sandbox)
    monkeypatch.setattr("modal.App.lookup", MagicMock())
    monkeypatch.setattr("modal.Image.from_id", MagicMock())
    monkeypatch.setattr("modal.Secret.from_dict", lambda raw: dict(raw))
    monkeypatch.setattr("modal.Sandbox.create", create)
    return create


def _launch(tmp_path, request: LaunchRequest):
    return SandboxLauncher(
        repo_root=tmp_path,
        build_image_fn=MagicMock(return_value=MagicMock()),
        load_pubkey_fn=lambda: "ssh-ed25519 AAAAFEEDBACKTEST test@example",
        append_ssh_fn=MagicMock(return_value=True),
        resolve_git_identity_fn=lambda: {},
        resolve_provenance_fn=lambda repo_root: {},
        resolve_vault_bundle_fn=lambda *args, **kwargs: None,
    ).launch(request)


def _delivered(create: MagicMock) -> dict:
    """Every variable the launch's Modal Secrets deliver to the sandbox."""
    delivered: dict = {}
    for secret in create.call_args.kwargs["secrets"]:
        delivered.update(secret)
    return delivered


def _warning_lines(output: str) -> list[str]:
    return [line for line in output.splitlines() if line.startswith("⚠️")]


def test_a_repository_launch_mints_project_records_and_agent_feedback(tmp_path, factory_api, modal):
    _launch(tmp_path, LaunchRequest(repo=REPOSITORY))

    assert factory_api.posts == [(f"{ENDPOINT}/api/sandbox-credentials", OPERATOR_AUTH, REPOSITORY_BODY)]
    assert _delivered(modal)["FACTORY_API_TOKEN"] == TOKEN
    assert _delivered(modal)["FACTORY_API_URL"] == ENDPOINT


def test_a_standalone_launch_mints_a_feedback_only_credential_that_modal_delivers(tmp_path, factory_api, modal):
    _launch(tmp_path, LaunchRequest(name="scratch-box"))

    assert factory_api.bodies() == [STANDALONE_BODY]
    assert _delivered(modal)["FACTORY_API_TOKEN"] == TOKEN
    assert _delivered(modal)["FACTORY_API_URL"] == ENDPOINT
    assert modal.call_args.kwargs["env"]["NO_REPO"] == "1"



@pytest.mark.parametrize(
    ("request_fields", "expected_body"),
    [
        ({"repo": REPOSITORY, "admin": True}, ADMIN_REPOSITORY_BODY),
        ({"name": "scratch-box", "admin": True}, ADMIN_STANDALONE_BODY),
    ],
    ids=["repository", "standalone"],
)
def test_an_admin_launch_never_carries_the_factory_test_user_action(
    tmp_path, factory_api, modal, request_fields, expected_body
):
    _launch(tmp_path, LaunchRequest(**request_fields))

    assert factory_api.bodies() == [expected_body]
    assert _delivered(modal)["FACTORY_API_TOKEN"] == TOKEN
    assert _delivered(modal)["FACTORY_API_URL"] == ENDPOINT


def test_the_token_reaches_only_the_modal_secret_never_the_env_logs_or_response(tmp_path, factory_api, modal, capsys):
    running = _launch(tmp_path, LaunchRequest(name="scratch-box"))
    printed = capsys.readouterr()
    output = printed.out + printed.err
    env = modal.call_args.kwargs["env"]

    assert "FACTORY_API_TOKEN" not in env and TOKEN not in json.dumps(env)
    assert TOKEN not in output and "feedback-secret-value" not in output
    assert "private-password" not in output and OPERATOR_AUTH not in output
    assert TOKEN not in running.response.model_dump_json()


@pytest.mark.parametrize(
    "request_fields",
    [{"repo": REPOSITORY}, {"name": "scratch-box"}],
    ids=["repository", "standalone"],
)
def test_a_refused_mint_launches_without_the_variables_and_warns(tmp_path, factory_api, modal, capsys, request_fields):
    factory_api.failure = urllib.error.URLError("connection refused")

    running = _launch(tmp_path, LaunchRequest(**request_fields))

    assert running.sandbox_id == "sb-feedback-1"
    assert modal.call_count == 1
    assert "FACTORY_API_TOKEN" not in _delivered(modal) and "FACTORY_API_URL" not in _delivered(modal)
    warnings = _warning_lines(capsys.readouterr().out)
    assert any("credential" in line for line in warnings), warnings


def test_a_launch_without_a_factory_endpoint_sends_nothing_and_still_launches(tmp_path, factory_api, modal, monkeypatch, capsys):
    monkeypatch.delenv("MODAL_SANDBOX_ENDPOINT_URL")

    _launch(tmp_path, LaunchRequest(name="scratch-box"))

    assert factory_api.posts == []
    assert modal.call_count == 1
    assert "FACTORY_API_TOKEN" not in _delivered(modal)
    assert any("credential" in line for line in _warning_lines(capsys.readouterr().out))


@pytest.mark.parametrize("kind", ["repository", "standalone"])
def test_a_snapshot_resume_mints_again_for_its_own_scope(tmp_path, factory_api, modal, monkeypatch, kind):
    monkeypatch.setattr("sandbox.snapshots.get_snapshot", lambda image_id, *args, **kwargs: SNAPSHOT_RECORDS[kind])
    expected_body = REPOSITORY_BODY if kind == "repository" else STANDALONE_BODY

    _launch(tmp_path, LaunchRequest(from_snapshot="im-resume-1", snapshot_has_t3=True))

    assert factory_api.bodies() == [expected_body]
    assert _delivered(modal)["FACTORY_API_TOKEN"] == TOKEN


@pytest.mark.parametrize(
    ("repository", "admin", "actions"),
    [
        pytest.param(REPOSITORY, False, ("project-records", "agent-feedback", "factory-test-user"), id="repository"),
        pytest.param(None, False, ("agent-feedback", "factory-test-user"), id="standalone"),
        pytest.param(REPOSITORY, True, ("project-records", "agent-feedback"), id="admin-repository"),
        pytest.param(None, True, ("agent-feedback",), id="admin-standalone"),
    ],
)
def test_a_factory_host_issues_the_same_scopes_from_its_own_store(monkeypatch, repository, admin, actions):
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    store = FeedbackStore()
    monkeypatch.setattr("sandbox.sandbox_credentials._store.default_sandbox_credential_store", lambda: store)
    config = {"FACTORY_BACKEND_LOCAL": "1", "APPS_BASE_DOMAIN": "factory.example.com"}

    env = credential_launch.mint_launch_credential(repository, config, admin=admin)

    assert store.issued == [(repository, actions)]
    assert env == {"FACTORY_API_TOKEN": TOKEN, "FACTORY_API_URL": "https://api.factory.example.com"}


def test_a_factory_host_store_that_refuses_warns_and_returns_no_variables(monkeypatch):
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    store = FeedbackStore(failure=RuntimeError("store unavailable"))
    monkeypatch.setattr("sandbox.sandbox_credentials._store.default_sandbox_credential_store", lambda: store)
    warnings: list[str] = []
    config = {"FACTORY_BACKEND_LOCAL": "1", "APPS_BASE_DOMAIN": "factory.example.com"}

    env = credential_launch.mint_launch_credential(None, config, warn=warnings.append)

    assert env == {}
    assert len(warnings) == 1 and "credential" in warnings[0]
    assert "store unavailable" not in warnings[0] and TOKEN not in warnings[0]
