"""Routes for scoped Vercel dashboard refresh and explicit submission recovery."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from sandbox.vercel._routes import create_router
from sandbox.vercel._service import VercelError
import pytest

pytestmark = pytest.mark.slow_sandbox

COMMIT = "a" * 40


class FakeDashboards:
    def __init__(self):
        self.calls = []

    def deploy(self, commit, kinds=None, *, recover=False):
        self.calls.append(("deploy", commit, kinds, recover))
        if not recover and kinds == ["blocked"]:
            raise VercelError("The Vercel dashboard submission has an uncertain outcome.", status=409)
        return {"data": {"commit": commit}}

    def refresh(self, kinds=None):
        self.calls.append(("refresh", kinds))
        return {"data": {"kinds": kinds}}


def _client(dashboards):
    app = FastAPI()
    app.include_router(create_router(object(), dashboards=dashboards))
    return TestClient(app)


def test_refresh_route_forwards_requested_kinds_and_accepts_no_body():
    dashboards = FakeDashboards()
    client = _client(dashboards)

    scoped = client.post("/api/vercel/dashboards/refresh", json={"kinds": ["dashboard"]})
    unscoped = client.post("/api/vercel/dashboards/refresh")
    empty = client.post("/api/vercel/dashboards/refresh", json={})

    assert scoped.status_code == 200
    assert scoped.json() == {"data": {"kinds": ["dashboard"]}}
    assert unscoped.status_code == 200
    assert empty.status_code == 200
    assert dashboards.calls == [
        ("refresh", ["dashboard"]), ("refresh", None), ("refresh", None),
    ]


def test_deploy_route_forwards_kinds_and_explicit_recovery():
    dashboards = FakeDashboards()
    client = _client(dashboards)

    recovered = client.post("/api/vercel/dashboards/deploy", json={
        "commit": COMMIT, "kinds": ["dashboard"], "recover": True,
    })
    plain = client.post("/api/vercel/dashboards/deploy", json={"commit": COMMIT})

    assert recovered.status_code == 200
    assert plain.status_code == 200
    assert dashboards.calls == [
        ("deploy", COMMIT, ["dashboard"], True),
        ("deploy", COMMIT, None, False),
    ]


def test_refresh_route_maps_a_provider_error_to_http_status():
    class RefusingDashboards:
        def refresh(self, kinds=None):
            raise VercelError(f"Unknown Vercel dashboard kind(s): {', '.join(kinds or [])}.", status=400)

    client = _client(RefusingDashboards())

    response = client.post("/api/vercel/dashboards/refresh", json={"kinds": ["other"]})

    assert response.status_code == 400
    assert "Unknown Vercel dashboard kind" in response.json()["detail"]
