"""GET /api/launch-options: the structural manifest, Basic-authenticated like the other Factory Backend routes."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sandbox.deployments import _admission
from sandbox.launch_options import LAUNCH_OPTIONS
from sandbox.web import create_app

URL = "/api/launch-options"
FIXTURE = (
    Path(__file__).resolve().parents[3]
    / "dashboard/packages/types/src/launch-options.json"
)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private-password")
    monkeypatch.delenv("FACTORY_MAINTENANCE_TRACKING", raising=False)
    with TestClient(create_app()) as client:
        client.auth = ("operator", "private-password")
        yield client


def test_manifest_requires_basic_auth(client):
    client.auth = None
    response = client.get(URL)
    assert response.status_code == 401
    assert "Authorization" not in response.text


def test_dashboard_manifest_fixture_equals_the_backend_route(client):
    expected = json.loads(FIXTURE.read_text(encoding="utf-8"))
    response = client.get(URL)
    assert response.status_code == 200
    assert response.json() == expected


def test_manifest_has_one_structural_entry_per_launch_option_in_command_line_order(
    client,
):
    rows = client.get(URL).json()
    assert [row["name"] for row in rows] == [option.name for option in LAUNCH_OPTIONS]
    assert all(row["flag"].startswith("--") and row["help"] for row in rows)
    assert {row["value_type"] for row in rows} <= {"flag", "integer", "string"}


def test_matched_options_expose_the_feature_and_its_match_order(client):
    matched = [row for row in client.get(URL).json() if row["matched"]]
    assert [
        (row["feature"], row["feature_rank"])
        for row in sorted(matched, key=lambda row: row["feature_rank"])
    ] == [
        ("vm", 1),
        ("react_native", 2),
        ("xfce", 4),
        ("modal", 5),
        ("sops", 6),
    ]


def test_manifest_stays_readable_during_maintenance():
    assert _admission.is_read_only_http_request("GET", URL)
