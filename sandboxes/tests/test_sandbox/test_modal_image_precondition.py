"""A Modal launch refuses before any Modal call when its Development Sandbox environment image is not published (ADR 0201).

The stream route runs for real, so the route, the launcher and the image check are exercised together. The only
fakes are the GHCR digest lookup and Modal's own API. No test hardcodes an image fingerprint: it changes with every
backend commit, so the assertions use the tag the lookup was asked for.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from sandbox.web import app
from shared.image._registry import RegistryError
from shared.image._sandbox import build_sandbox_image

DIGEST = "sha256:" + "ab" * 32

# The body the Fresh Sandbox dialog posts for a default standalone Modal launch.
DASHBOARD_MODAL_LAUNCH = {
    "profile_preview": None,
    "mode": "standalone",
    "repo": None,
    "github_branch": "main",
    "testing": False,
    "name": "image-check",
    "t3_connect": True,
    "launch_id": None,
    "backend": "modal",
    "backend_device": None,
    "profile": None,
    "vm": True,
    "memory": 1,
    "no_cloudflare": False,
    "full_clone": False,
}


@pytest.fixture
def modal_stream(monkeypatch):
    """Replaces only the credential read and Modal's API; yields the Modal mocks that a refused launch must not reach."""
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret")
    monkeypatch.setenv("GHCR_OWNER", "Example-Owner")
    creds = SimpleNamespace(gh_token=None, gh_org_name=None, extra_env={})
    with (
        patch("sandbox.launcher.resolve_factory_credentials", return_value=creds),
        patch("modal.App.lookup", MagicMock(return_value=MagicMock())),
        patch("modal.Image.from_registry") as pull,
        patch(
            "modal.Sandbox.create",
            side_effect=AssertionError("a refused launch must not create a Modal sandbox"),
        ) as create,
    ):
        yield SimpleNamespace(pull=pull, create=create)


def _stream(body: dict) -> list[dict]:
    response = TestClient(app).post("/api/sandboxes/stream", json=body, auth=("operator", "secret"))
    assert response.status_code == 200
    return [json.loads(line.removeprefix("data: ")) for line in response.text.splitlines() if line.startswith("data: ")]


def _error_details(events: list[dict]) -> list[str]:
    return [event["detail"] for event in events if event["type"] == "error"]


def test_an_unpublished_environment_image_refuses_the_modal_launch_before_any_modal_call(modal_stream):
    with patch("shared.image._base.published_digest", return_value=None) as lookup:
        events = _stream(DASHBOARD_MODAL_LAUNCH)
    repository, tag = lookup.call_args.args

    details = _error_details(events)
    assert len(details) == 1, events
    assert repository.startswith("ghcr.io/") and tag.startswith("env-")
    assert details[0].startswith("Failed to launch sandbox: The Development Sandbox environment image")
    assert f"({repository}:{tag})" in details[0], "the refusal must name the exact image to publish"
    modal_stream.pull.assert_not_called()
    modal_stream.create.assert_not_called()


def test_a_registry_fault_is_reported_as_unchecked_not_as_a_missing_image(modal_stream):
    with patch("shared.image._base.published_digest", side_effect=RegistryError("GHCR answered HTTP 503.")):
        events = _stream(DASHBOARD_MODAL_LAUNCH)

    details = _error_details(events)
    assert len(details) == 1, events
    assert "could not be checked on GHCR" in details[0]
    assert "not published" not in details[0], "a transient registry fault must not tell the operator to publish"
    modal_stream.pull.assert_not_called()
    modal_stream.create.assert_not_called()


def test_a_published_environment_image_is_pulled_by_its_digest(monkeypatch):
    monkeypatch.setenv("GHCR_OWNER", "Example-Owner")
    with (
        patch("shared.image._base.published_digest", return_value=DIGEST) as lookup,
        patch("modal.Image.from_registry") as pull,
    ):
        build_sandbox_image()

    repository, _tag = lookup.call_args.args
    pull.assert_called_once_with(f"{repository}@{DIGEST}")
