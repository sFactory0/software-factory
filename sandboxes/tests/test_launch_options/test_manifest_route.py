"""GET /api/launch-options: the structural manifest, Basic-authenticated like the other Factory Backend routes."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sandbox.deployments import _admission
from sandbox.launch_options import LAUNCH_OPTIONS
from sandbox.web import create_app

pytestmark = pytest.mark.slow_sandbox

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


def test_dashboard_manifest_projection_stays_in_sync_and_declares_dialog_metadata(tmp_path):
    from pathlib import Path
    from sandbox.launch_options import (
        DASHBOARD_MANIFEST_REL_PATH,
        ADMIN_TOOLING,
        check_dashboard_manifest,
        render_dashboard_manifest_json,
    )

    repo_root = Path(__file__).resolve().parents[3]
    assert check_dashboard_manifest(repo_root) is None

    stale_file = tmp_path / DASHBOARD_MANIFEST_REL_PATH
    stale_file.parent.mkdir(parents=True)
    stale_file.write_text("[]\n", encoding="utf-8")
    drift = check_dashboard_manifest(tmp_path)
    assert drift is not None and "stale" in drift

    rows = {row["name"]: row for row in __import__("json").loads(render_dashboard_manifest_json())}
    for tool in ADMIN_TOOLING:
        assert rows[tool]["dashboard"]["fresh"] == "hidden"
        assert rows[tool]["dashboard"]["omit_when_hidden_in_fresh"] is True
        assert rows[tool]["dashboard"]["snapshot"] == "readonly"
        assert rows[tool]["dashboard"]["retained"] is True
    assert rows["full_clone"]["dashboard"]["fresh_scope"] == "repo"
    assert rows["full_clone"]["dashboard"]["snapshot"] == "omitted"
    assert rows["profile"]["dashboard"]["fresh"] == "editable"
    assert rows["profile"]["dashboard"]["snapshot"] == "editable"
    admin = rows["admin"]
    assert admin["flag"] == "--admin" and admin["default"] is False
    assert admin["dashboard"]["label"] == "Is this admin sandbox?"
    assert admin["dashboard"]["fresh"] == "editable"
    assert admin["dashboard"]["fresh_default"] is True
    assert admin["dashboard"]["fresh_scope"] == "all"
    assert admin["dashboard"]["backends"] == []
    assert admin["dashboard"]["snapshot"] == "readonly"
    assert admin["dashboard"]["retained"] is True
