"""The all-profiles sandbox listing reports each profile's status, so a failed profile reads as failed, not absent.

`GET /api/sandboxes?profile=all&include_profile_status=true` returns `{"sandboxes": rows, "profiles": statuses}`. The
default response stays the bare row list. Modal is mocked at the client and Sandbox.list seams; the real lifecycle
listing and route run. Kept beside test_web_api.py, which is at the 500-line budget (ADR 0027).
"""

import base64
import os
from contextlib import ExitStack
from unittest.mock import MagicMock, patch

import modal
import pytest
from fastapi.testclient import TestClient

from sandbox.lifecycle import clear_sandbox_metadata_cache
from sandbox.profiles import ProfileConfigError, clear_client_cache
from sandbox.web import app

pytestmark = pytest.mark.slow_sandbox

PROFILES = {
    "alpha": {"token_id": "ak-alpha", "token_secret": "as-alpha"},
    "beta": {"token_id": "ak-beta", "token_secret": "as-beta"},
    "gamma": {"token_id": "ak-gamma", "token_secret": "as-gamma"},
}

#: The row fields every listing response carried before include_profile_status existed (characterization).
EXISTING_ROW_FIELDS = {
    "id", "name", "running", "exit_code", "app_name", "profile", "ssh_command", "ssh_config", "t3_pair_url",
    "created_at", "timeout_secs", "software_factory_commit", "backend", "features", "workspace_count",
}


@pytest.fixture(autouse=True)
def _fresh_caches():
    clear_sandbox_metadata_cache()
    clear_client_cache()
    yield
    clear_sandbox_metadata_cache()
    clear_client_cache()


@pytest.fixture
def client():
    auth = base64.b64encode(b"operator:password").decode()
    with patch.dict(os.environ, {"WEB_UI_USERNAME": "operator", "WEB_UI_PASSWORD": "password"}):
        yield TestClient(app, headers={"Authorization": f"Basic {auth}"})


class _FakeClient:
    def __init__(self, token_id):
        self.token_id = token_id


def _running_sandbox(object_id, tags):
    sb = MagicMock(spec=["object_id", "poll", "get_tags", "exec", "tunnels", "_app_id"])
    sb.object_id = object_id
    sb.poll.return_value = None
    sb._app_id = "ap-1"
    sb.get_tags.return_value = tags
    sb.tunnels.return_value = {}
    return sb


def _sandbox_list(client=None, app_id=None):
    """alpha holds one running sandbox, gamma holds none, and beta's listing fails."""
    if client.token_id == "ak-beta":
        raise RuntimeError("listing unavailable")
    if client.token_id == "ak-alpha":
        return [_running_sandbox("sb-alpha", {"instance_name": "software-factory-alpha", "app_name": "software-factory"})]
    return []


def _patched_modal(list_side_effect=_sandbox_list, client_errors=None, profile_list_error=None):
    """Patches the profile source and Modal clients; returns the patches to enter together.

    `profile_list_error` makes every read of the profile list raise that error, as an unreadable configuration does.
    """
    def from_credentials(token_id, token_secret):
        if client_errors and token_id in client_errors:
            raise RuntimeError(client_errors[token_id])
        return _FakeClient(token_id)

    # The unscoped (all-Apps) listing enumerates the Environment's live Apps first; one App stands in for them all.
    environment = MagicMock()
    environment.apps.list.return_value = [MagicMock(app_id="ap-1")]
    profile_source = {"side_effect": profile_list_error} if profile_list_error else {"return_value": PROFILES}
    return [
        patch("sandbox.profiles.load_profiles_config", **profile_source),
        patch("sandbox._profile_listing.load_profiles_config", **profile_source),
        patch("modal.Client.from_credentials", side_effect=from_credentials),
        patch("modal.Environment.from_context", return_value=environment),
        patch("modal.Sandbox.list", side_effect=list_side_effect),
    ]


def _get(client, url, patches):
    with ExitStack() as stack:
        for patched in patches:
            stack.enter_context(patched)
        return client.get(url)


def test_failed_profile_is_reported_with_its_error_and_no_rows(client):
    response = _get(client, "/api/sandboxes?profile=all&include_profile_status=true", _patched_modal())

    assert response.status_code == 200
    body = response.json()
    assert isinstance(body, dict), "the opted-in response carries a top-level profiles key next to the rows"
    assert body["profiles"] == [
        {"profile": "alpha", "status": "ok", "error": None, "rows": 1},
        {"profile": "beta", "status": "error", "error": "listing unavailable", "rows": 0},
        {"profile": "gamma", "status": "ok", "error": None, "rows": 0},
    ]
    # beta's absence from the rows is explicit: its status says error with zero rows, and no row names beta.
    assert [row["id"] for row in body["sandboxes"]] == ["sb-alpha"]
    assert not [row for row in body["sandboxes"] if row["profile"] == "beta"]
    # The rows are the same rows the default response returns: the status key adds no row and changes none.
    assert body["sandboxes"] == _get(client, "/api/sandboxes?profile=all", _patched_modal()).json()


def test_default_all_profiles_response_stays_the_bare_row_list(client):
    default = _get(client, "/api/sandboxes?profile=all", _patched_modal()).json()

    assert isinstance(default, list)
    assert [row["id"] for row in default] == ["sb-alpha"]
    row = default[0]
    assert set(row) == EXISTING_ROW_FIELDS
    assert (row["name"], row["app_name"], row["profile"], row["running"]) == (
        "software-factory-alpha", "software-factory", "alpha", True,
    )


def test_profile_whose_client_cannot_be_built_is_reported_with_its_message(client):
    patches = _patched_modal(client_errors={"ak-beta": "bad token"})
    body = _get(client, "/api/sandboxes?profile=all&include_profile_status=true", patches).json()

    beta = next(entry for entry in body["profiles"] if entry["profile"] == "beta")
    assert beta == {"profile": "beta", "status": "error", "error": "bad token", "rows": 0}
    assert [row["id"] for row in body["sandboxes"]] == ["sb-alpha"]


def test_profile_status_is_reported_only_for_profile_all(client):
    response = _get(client, "/api/sandboxes?profile=alpha&include_profile_status=true", _patched_modal())

    assert response.status_code == 400
    assert "profile=all" in response.json()["detail"]


def test_unreadable_profile_list_is_one_named_all_error_and_the_response_is_200(client):
    """Both reads of the profile list raise: the listing answers 200 with one `all` entry that names the error once."""
    response = _get(
        client,
        "/api/sandboxes?profile=all&include_profile_status=true",
        _patched_modal(profile_list_error=RuntimeError("profile list unreadable")),
    )

    assert response.status_code == 200
    assert response.json() == {
        "sandboxes": [],
        "profiles": [{"profile": "all", "status": "error", "error": "profile list unreadable", "rows": 0}],
    }


def test_profile_list_unreadable_at_the_status_read_is_named_once(client):
    """beta's client cannot be built and its status read then fails: beta reads as failed, and the `all` entry
    names the list failure once."""
    patches = _patched_modal(client_errors={"ak-beta": "bad token"}) + [
        patch("sandbox._profile_listing.get_profile_status", side_effect=RuntimeError("profile list unreadable")),
    ]
    response = _get(client, "/api/sandboxes?profile=all&include_profile_status=true", patches)

    assert response.status_code == 200
    body = response.json()
    assert [entry for entry in body["profiles"] if entry["profile"] == "all"] == [
        {"profile": "all", "status": "error", "error": "profile list unreadable", "rows": 0},
    ]
    beta = next(entry for entry in body["profiles"] if entry["profile"] == "beta")
    assert beta == {"profile": "beta", "status": "error", "error": "client could not be built", "rows": 0}
    assert [row["id"] for row in body["sandboxes"]] == ["sb-alpha"]


def _app_lookup_failing_for_beta(error):
    """Every profile's App lookup finds App ap-1, except beta's, which raises `error`."""
    def lookup(name, client=None):
        if client.token_id == "ak-beta":
            raise error
        return MagicMock(app_id="ap-1")

    return lookup


@pytest.mark.parametrize(("error", "beta"), [
    (
        modal.exception.NotFoundError("App 'software-factory' not found"),
        {"profile": "beta", "status": "ok", "error": None, "rows": 0},
    ),
    (RuntimeError("auth rejected"), {"profile": "beta", "status": "error", "error": "auth rejected", "rows": 0}),
], ids=["app-not-found", "other-lookup-failure"])
def test_app_lookup_answer_decides_whether_a_profile_reads_ok_or_error(client, error, beta):
    """A NotFound App lookup is an empty profile, as in cost lookups; any other lookup failure reads as error."""
    patches = _patched_modal() + [patch("modal.App.lookup", side_effect=_app_lookup_failing_for_beta(error))]
    url = "/api/sandboxes?profile=all&include_profile_status=true&app_name=software-factory"

    body = _get(client, url, patches).json()

    assert next(entry for entry in body["profiles"] if entry["profile"] == "beta") == beta
    assert [row["id"] for row in body["sandboxes"]] == ["sb-alpha"]


def test_a_broken_profile_list_is_reported_as_an_error_status_not_an_environment_fallback(client):
    broken = ProfileConfigError(
        "modal config /tmp/modal.toml could not be read or parsed (TOMLDecodeError at line 4, column 5)"
    )
    with patch("sandbox.profiles.load_profiles_config", side_effect=broken), \
            patch("sandbox._profile_listing.load_profiles_config", side_effect=broken), \
            patch("modal.Client.from_env") as from_env:
        response = client.get("/api/sandboxes?profile=all&include_profile_status=true")

    assert response.status_code == 200
    assert response.json() == {
        "sandboxes": [],
        "profiles": [{"profile": "all", "status": "error", "error": str(broken), "rows": 0}],
    }
    from_env.assert_not_called()
