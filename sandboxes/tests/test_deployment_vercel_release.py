"""Vercel dashboard release submits once, then explicit Refresh queries once and verifies."""

from __future__ import annotations

import httpx
import pytest

from sandbox.deployments._progress import ProviderWaitFailed, WaitingForProvider, _now_iso
from sandbox.deployments._vercel_release import VercelReleaseError, release_vercel_dashboards

COMMIT = "a" * 40
AUTH = ("operator", "secret")
DEPLOYMENTS_BUILDING = {
    "dashboard": {"id": "dpl-1", "state": "BUILDING", "verified": False},
    "deployer": {"id": "dpl-2", "state": "QUEUED", "verified": False},
}
DEPLOYMENTS_READY = {
    "dashboard": {"id": "dpl-1", "state": "READY", "verified": True},
    "deployer": {"id": "dpl-2", "state": "READY", "verified": True},
}


def _response(status: int = 200, payload: dict | None = None) -> httpx.Response:
    return httpx.Response(status, json=payload, request=httpx.Request("GET", "https://api.example"))


ARCHIVE = b"pinned-source-archive"


def _upload(status: int = 200):
    """The archive upload that a submission sends before it asks the Factory Backend to deploy (issue #782)."""
    return (f"/api/vercel/source/{COMMIT}", _response(status=status, payload={"commit": COMMIT, "bytes": len(ARCHIVE)}))


def _fake_sequence(script):
    calls = []

    def send(method: str, url: str, **kwargs):
        calls.append((method, url, kwargs))
        if not script:
            raise AssertionError(f"unexpected request {method} {url}")
        expected_path, response = script.pop(0)
        if not url.endswith(expected_path):
            raise AssertionError(f"expected {expected_path}, got {url}")
        return response

    return send, calls


def _run(script, *, kinds=None, checkpoint=None):
    send, calls = _fake_sequence(script)
    logs = []
    verified = []

    def verify(origin, auth):
        verified.append((origin, auth))

    data = release_vercel_dashboards(
        domain="apps.example.com",
        values={},
        auth=AUTH,
        commit=COMMIT,
        log=logs.append,
        kinds=kinds,
        checkpoint=checkpoint,
        request=send,
        verify_usage=verify,
        source_archive=lambda: ARCHIVE,
    )
    return data, calls, logs, verified


def _waiting(script, *, kinds=None):
    with pytest.raises(WaitingForProvider) as raised:
        _run(script, kinds=kinds)
    return raised.value.checkpoint


def test_submission_persists_a_checkpoint_without_polling_or_refreshing():
    checkpoint = _waiting([
        ("/api/vercel/dashboards", _response(payload={"data": None})),
        _upload(),
        ("/api/vercel/dashboards/deploy", _response(payload={
            "data": {"commit": COMMIT, "complete": False, "deployments": DEPLOYMENTS_BUILDING,
                     "deployment_commits": {"dashboard": COMMIT, "deployer": COMMIT}},
        })),
    ], kinds=["dashboard"])
    assert checkpoint.wait_kind == "deployment"
    assert checkpoint.kind == "dashboard"
    assert checkpoint.commit == COMMIT
    assert checkpoint.deployment_ids == {"dashboard": "dpl-1"}
    assert checkpoint.deployment_commits == {"dashboard": COMMIT}
    assert checkpoint.deployment_states == {"dashboard": "BUILDING"}
    assert checkpoint.provider_state == "dashboard BUILDING"
    assert checkpoint.refresh_requested_at is None


def test_explicit_refresh_queries_only_the_requested_kind_once_and_verifies_completion():
    base = _waiting([
        ("/api/vercel/dashboards", _response(payload={"data": None})),
        _upload(),
        ("/api/vercel/dashboards/deploy", _response(payload={
            "data": {"commit": COMMIT, "complete": False, "deployments": DEPLOYMENTS_BUILDING,
                     "deployment_commits": {"dashboard": COMMIT, "deployer": COMMIT}},
        })),
    ], kinds=["dashboard"])
    checkpoint = base.touched(refresh_requested_at=_now_iso())
    data, calls, logs, verified = _run([
        ("/api/vercel/dashboards/refresh", _response(payload={
            "data": {"commit": COMMIT, "complete": True, "deployments": DEPLOYMENTS_READY,
                     "deployment_commits": {"dashboard": COMMIT, "deployer": COMMIT}},
        })),
    ], kinds=["dashboard"], checkpoint=checkpoint)
    assert data["complete"] is True
    assert [(method, url.rsplit("/api", 1)[1], kwargs) for method, url, kwargs in calls] == [
        ("POST", "/vercel/dashboards/refresh", {
            "auth": AUTH, "json": {"kinds": ["dashboard"]}, "timeout": 120,
        }),
    ]
    assert verified == [("https://api.apps.example.com", AUTH)]
    assert logs[-1] == "✓ Vercel Dashboards are live at the pinned commit."


def test_refresh_that_is_still_building_stays_waiting_without_automatic_calls():
    base = _waiting([
        ("/api/vercel/dashboards", _response(payload={"data": None})),
        _upload(),
        ("/api/vercel/dashboards/deploy", _response(payload={
            "data": {"commit": COMMIT, "complete": False, "deployments": DEPLOYMENTS_BUILDING,
                     "deployment_commits": {"dashboard": COMMIT, "deployer": COMMIT}},
        })),
    ], kinds=["dashboard"])
    checkpoint = base.touched(refresh_requested_at=_now_iso())
    with pytest.raises(WaitingForProvider) as raised:
        _run([
            ("/api/vercel/dashboards/refresh", _response(payload={
                "data": {"commit": COMMIT, "complete": False, "deployments": DEPLOYMENTS_BUILDING,
                         "deployment_commits": {"dashboard": COMMIT, "deployer": COMMIT}},
            })),
        ], kinds=["dashboard"], checkpoint=checkpoint)
    updated = raised.value.checkpoint
    assert updated.wait_kind == "deployment"
    assert updated.last_refresh_at is not None
    assert updated.refresh_requested_at is None
    assert updated.deployment_states == {"dashboard": "BUILDING"}


def test_terminal_provider_failure_becomes_a_checkpoint_failure_for_partial_retry():
    base = _waiting([
        ("/api/vercel/dashboards", _response(payload={"data": None})),
        _upload(),
        ("/api/vercel/dashboards/deploy", _response(payload={
            "data": {"commit": COMMIT, "complete": False, "deployments": DEPLOYMENTS_BUILDING,
                     "deployment_commits": {"dashboard": COMMIT}},
        })),
    ], kinds=["dashboard"])
    failed = {"dashboard": {"id": "dpl-1", "state": "ERROR", "verified": False}}
    with pytest.raises(ProviderWaitFailed) as raised:
        _run([
            ("/api/vercel/dashboards/refresh", _response(payload={
                "data": {"commit": COMMIT, "complete": False, "deployments": failed,
                         "deployment_commits": {"dashboard": COMMIT}},
            })),
        ], kinds=["dashboard"], checkpoint=base.touched(refresh_requested_at=_now_iso()))
    assert "Vercel Dashboard deployment failed" in str(raised.value)
    assert raised.value.checkpoint.error
    assert raised.value.checkpoint.deployment_states == {"dashboard": "ERROR"}


def test_existing_release_at_commit_is_not_submitted_again():
    send, calls = _fake_sequence([
        ("/api/vercel/dashboards", _response(payload={
            "data": {"commit": COMMIT, "complete": False, "deployments": DEPLOYMENTS_BUILDING,
                     "deployment_commits": {"dashboard": COMMIT}},
        })),
    ])
    with pytest.raises(WaitingForProvider) as raised:
        release_vercel_dashboards(
            domain="apps.example.com", values={}, auth=AUTH, commit=COMMIT, log=lambda _: None,
            kinds=["dashboard"], request=send,
        )
    assert raised.value.checkpoint.deployment_ids == {"dashboard": "dpl-1"}
    assert [method for method, _, _ in calls] == ["GET"]


def test_previous_failed_release_is_submitted_again_until_explicit_refresh():
    failed = {"dashboard": {"id": "dpl-old", "state": "ERROR"}}
    checkpoint = _waiting([
        ("/api/vercel/dashboards", _response(payload={
            "data": {"commit": COMMIT, "complete": False, "deployments": failed,
                     "deployment_commits": {"dashboard": COMMIT}},
        })),
        _upload(),
        ("/api/vercel/dashboards/deploy", _response(payload={
            "data": {"commit": COMMIT, "complete": False, "deployments": DEPLOYMENTS_BUILDING,
                     "deployment_commits": {"dashboard": COMMIT}},
        })),
    ], kinds=["dashboard"])
    assert checkpoint.deployment_ids == {"dashboard": "dpl-1"}


def test_submission_http_error_names_the_action_and_provider_detail():
    with pytest.raises(VercelReleaseError, match=r"HTTP 401.*Vercel sign-in expired"):
        _run([
            ("/api/vercel/dashboards", _response(payload={"data": None})),
            _upload(),
            ("/api/vercel/dashboards/deploy", _response(
                status=401, payload={"detail": "Vercel sign-in expired. Reconnect in Settings."},
            )),
        ])


def test_refresh_query_error_is_recorded_without_automatic_calls():
    base = _waiting([
        ("/api/vercel/dashboards", _response(payload={"data": None})),
        _upload(),
        ("/api/vercel/dashboards/deploy", _response(payload={
            "data": {"commit": COMMIT, "complete": False, "deployments": DEPLOYMENTS_BUILDING,
                     "deployment_commits": {"dashboard": COMMIT}},
        })),
    ], kinds=["dashboard"])
    with pytest.raises(ProviderWaitFailed) as raised:
        _run([
            ("/api/vercel/dashboards/refresh", _response(status=503, payload={"detail": "backend unavailable"})),
        ], kinds=["dashboard"], checkpoint=base.touched(refresh_requested_at=_now_iso()))
    assert "backend unavailable" in str(raised.value)
    assert raised.value.checkpoint.provider_state == "refresh_failed"


def test_completed_other_dashboard_does_not_complete_requested_kind():
    base = _waiting([
        ("/api/vercel/dashboards", _response(payload={"data": None})),
        _upload(),
        ("/api/vercel/dashboards/deploy", _response(payload={
            "data": {"commit": COMMIT, "complete": False, "deployments": DEPLOYMENTS_BUILDING,
                     "deployment_commits": {"dashboard": COMMIT, "deployer": "b" * 40}},
        })),
    ], kinds=["dashboard"])
    with pytest.raises(WaitingForProvider):
        _run([
            ("/api/vercel/dashboards/refresh", _response(payload={
                "data": {"commit": COMMIT, "complete": True,
                         "deployments": {"dashboard": {"id": "dpl-1", "state": "BUILDING", "verified": False}},
                         "deployment_commits": {"dashboard": COMMIT}},
            })),
        ], kinds=["dashboard"], checkpoint=base.touched(refresh_requested_at=_now_iso()))
