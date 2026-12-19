"""The dashboard deployment job releases and verifies both Vercel dashboards."""

from __future__ import annotations

import httpx
import pytest

from sandbox.deployments._vercel_release import VercelReleaseError, release_vercel_dashboards

COMMIT = "a" * 40
AUTH = ("operator", "secret")
DEPLOYMENTS_BUILDING = {
    "dashboard": {"state": "BUILDING", "verified": False},
    "deployer": {"state": "QUEUED", "verified": False},
}
DEPLOYMENTS_READY = {
    "dashboard": {"state": "READY", "verified": True},
    "deployer": {"state": "READY", "verified": True},
}


def _response(status: int = 200, payload: dict | None = None) -> httpx.Response:
    return httpx.Response(status, json=payload, request=httpx.Request("GET", "https://api.example"))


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


def _run(script, *, timeout=900.0, poll_interval=10.0, kinds=None):
    send, calls = _fake_sequence(script)
    state = {"now": 0.0}
    logs = []
    verified = []

    def sleep(seconds):
        state["now"] += seconds

    def verify(origin, auth):
        verified.append((origin, auth))

    data = release_vercel_dashboards(
        domain="apps.example.com",
        values={},
        auth=AUTH,
        commit=COMMIT,
        log=logs.append,
        kinds=kinds,
        timeout=timeout,
        poll_interval=poll_interval,
        clock=lambda: state["now"],
        sleep=sleep,
        request=send,
        verify_usage=verify,
    )
    return data, calls, logs, verified


def test_release_submits_both_dashboards_then_waits_for_both_domains():
    data, calls, logs, verified = _run([
        ("/api/vercel/dashboards", _response(payload={"data": None})),
        ("/api/vercel/dashboards/deploy", _response(payload={
            "data": {"commit": COMMIT, "complete": False, "deployments": DEPLOYMENTS_BUILDING},
        })),
        ("/api/vercel/dashboards/refresh", _response(payload={
            "data": {"commit": COMMIT, "complete": False, "deployments": DEPLOYMENTS_BUILDING},
        })),
        ("/api/vercel/dashboards/refresh", _response(payload={
            "data": {"commit": COMMIT, "complete": True, "deployments": DEPLOYMENTS_READY},
        })),
    ])

    assert data["complete"] is True
    assert [(method, url.rsplit("/api", 1)[1]) for method, url, _ in calls] == [
        ("GET", "/vercel/dashboards"),
        ("POST", "/vercel/dashboards/deploy"),
        ("POST", "/vercel/dashboards/refresh"),
        ("POST", "/vercel/dashboards/refresh"),
    ]
    assert all(url.startswith("https://api.apps.example.com/") for _, url, _ in calls)
    assert all(kwargs["auth"] == AUTH for _, _, kwargs in calls)
    assert calls[1][2]["json"] == {"commit": COMMIT}
    assert all(call[2]["json"] is None for call in calls if call[1].endswith("/dashboards/refresh"))
    assert verified == [("https://api.apps.example.com", AUTH)]
    assert "Releasing Vercel Dashboards at aaaaaaa..." in logs
    assert "✓ Vercel dashboard deployments submitted for both projects." in logs
    assert any("Vercel Dashboards:" in line and "dashboard BUILDING" in line for line in logs)
    assert logs[-1] == "✓ Vercel Dashboards are live at the pinned commit."


def test_an_existing_release_at_the_pinned_commit_is_not_submitted_twice():
    _, calls, logs, verified = _run([
        ("/api/vercel/dashboards", _response(payload={
            "data": {"commit": COMMIT, "complete": False, "deployments": DEPLOYMENTS_BUILDING},
        })),
        ("/api/vercel/dashboards/refresh", _response(payload={
            "data": {"commit": COMMIT, "complete": True, "deployments": DEPLOYMENTS_READY},
        })),
    ])

    assert [method for method, _, _ in calls] == ["GET", "POST"]
    assert "already submitted" in logs[0]
    assert verified == [("https://api.apps.example.com", AUTH)]


def test_a_previous_failed_release_is_submitted_again():
    failed = {"dashboard": {"state": "ERROR"}, "deployer": {"state": "READY", "verified": True}}
    _, calls, _, _ = _run([
        ("/api/vercel/dashboards", _response(payload={
            "data": {"commit": COMMIT, "complete": False, "deployments": failed},
        })),
        ("/api/vercel/dashboards/deploy", _response(payload={
            "data": {"commit": COMMIT, "complete": False, "deployments": DEPLOYMENTS_BUILDING},
        })),
        ("/api/vercel/dashboards/refresh", _response(payload={
            "data": {"commit": COMMIT, "complete": True, "deployments": DEPLOYMENTS_READY},
        })),
    ])

    assert [method for method, _, _ in calls] == ["GET", "POST", "POST"]
    assert calls[1][1].endswith("/api/vercel/dashboards/deploy")


def test_a_terminal_provider_failure_stops_without_waiting_for_timeout():
    failed = {"dashboard": {"state": "ERROR"}, "deployer": {"state": "BUILDING"}}
    with pytest.raises(VercelReleaseError, match="Vercel Dashboard deployment failed"):
        _run([
            ("/api/vercel/dashboards", _response(payload={"data": None})),
            ("/api/vercel/dashboards/deploy", _response(payload={
                "data": {"commit": COMMIT, "complete": False, "deployments": DEPLOYMENTS_BUILDING},
            })),
            ("/api/vercel/dashboards/refresh", _response(payload={
                "data": {"commit": COMMIT, "complete": False, "deployments": failed},
            })),
        ])


def test_a_submission_http_error_names_the_action_and_provider_detail():
    with pytest.raises(VercelReleaseError, match=r"HTTP 401.*Vercel sign-in expired"):
        _run([
            ("/api/vercel/dashboards", _response(payload={"data": None})),
            ("/api/vercel/dashboards/deploy", _response(
                status=401, payload={"detail": "Vercel sign-in expired. Reconnect in Settings."},
            )),
        ])


def test_waiting_past_the_deadline_reports_the_last_state():
    building = {"dashboard": {"state": "BUILDING"}, "deployer": {"state": "BUILDING"}}
    with pytest.raises(VercelReleaseError, match="did not become ready"):
        _run([
            ("/api/vercel/dashboards", _response(payload={"data": None})),
            ("/api/vercel/dashboards/deploy", _response(payload={
                "data": {"commit": COMMIT, "complete": False, "deployments": building},
            })),
            ("/api/vercel/dashboards/refresh", _response(payload={
                "data": {"commit": COMMIT, "complete": False, "deployments": building},
            })),
            ("/api/vercel/dashboards/refresh", _response(payload={
                "data": {"commit": COMMIT, "complete": False, "deployments": building},
            })),
            ("/api/vercel/dashboards/refresh", _response(payload={
                "data": {"commit": COMMIT, "complete": False, "deployments": building},
            })),
        ], timeout=20.0, poll_interval=10.0)


def test_only_changed_dashboard_kind_is_included_in_the_release_request():
    data, calls, logs, verified = _run([
        ("/api/vercel/dashboards", _response(payload={"data": None})),
        ("/api/vercel/dashboards/deploy", _response(payload={
            "data": {
                "commit": COMMIT, "complete": False,
                "deployment_commits": {"dashboard": COMMIT, "deployer": COMMIT},
                "deployments": DEPLOYMENTS_BUILDING,
            },
        })),
        ("/api/vercel/dashboards/refresh", _response(payload={
            "data": {
                "commit": COMMIT, "complete": True,
                "deployment_commits": {"dashboard": COMMIT, "deployer": COMMIT},
                "deployments": DEPLOYMENTS_READY,
            },
        })),
    ], kinds=["dashboard"])

    assert data["complete"] is True
    assert calls[1][2]["json"] == {"commit": COMMIT, "kinds": ["dashboard"]}
    assert all(
        call[2]["json"] == {"kinds": ["dashboard"]}
        for call in calls if call[1].endswith("/dashboards/refresh")
    )
    assert verified == [("https://api.apps.example.com", AUTH)]


def test_a_requested_kind_completes_even_when_another_dashboard_is_not_ready():
    data, calls, _, _ = _run([
        ("/api/vercel/dashboards", _response(payload={"data": None})),
        ("/api/vercel/dashboards/deploy", _response(payload={
            "data": {
                "commit": COMMIT, "complete": False,
                "deployment_commits": {"dashboard": COMMIT, "deployer": "b" * 40},
                "deployments": {"dashboard": {"state": "BUILDING", "verified": False},
                                "deployer": {"state": "ERROR", "verified": False}},
            },
        })),
        ("/api/vercel/dashboards/refresh", _response(payload={
            "data": {
                "commit": COMMIT, "complete": False,
                "deployment_commits": {"dashboard": COMMIT, "deployer": "b" * 40},
                "deployments": {"dashboard": {"state": "READY", "verified": True},
                                "deployer": {"state": "ERROR", "verified": False}},
            },
        })),
    ], kinds=["dashboard"])

    assert data["complete"] is False
    assert calls[1][2]["json"] == {"commit": COMMIT, "kinds": ["dashboard"]}
    assert all(
        call[2]["json"] == {"kinds": ["dashboard"]}
        for call in calls if call[1].endswith("/dashboards/refresh")
    )
