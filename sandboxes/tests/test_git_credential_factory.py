"""The Git credential helper exchanges only a launch capability, never a stored token (ADR 0202)."""

from __future__ import annotations

import importlib.util
import io
import json
from pathlib import Path
from unittest.mock import patch

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "shared" / "git_credential_factory.py"


def _helper():
    spec = importlib.util.spec_from_file_location("git_credential_factory", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_without_a_capability_it_is_silent_so_the_next_helper_applies(monkeypatch, capsys):
    monkeypatch.delenv("FACTORY_GITHUB_TOKEN_URL", raising=False)
    monkeypatch.delenv("FACTORY_GITHUB_CAPABILITY", raising=False)
    assert _helper().main(["git-credential-factory", "get"]) == 0
    assert capsys.readouterr().out == ""


def test_a_capability_is_exchanged_for_a_token(monkeypatch, capsys):
    monkeypatch.setenv(
        "FACTORY_GITHUB_TOKEN_URL",
        "https://factory.example.com/api/device-access/github-token",
    )
    monkeypatch.setenv("FACTORY_GITHUB_CAPABILITY", "a.b")
    body = json.dumps({"token": "ghs_scoped", "expires_at": "2026-12-13T07:00:00Z"}).encode()
    with patch("urllib.request.urlopen", return_value=_Response(body)) as opened:
        assert _helper().main(["git-credential-factory", "get"]) == 0
    opened.assert_called_once()
    assert capsys.readouterr().out == "username=x-access-token\npassword=ghs_scoped\n"


def test_a_failure_never_prints_the_capability_or_a_token(monkeypatch, capsys):
    monkeypatch.setenv(
        "FACTORY_GITHUB_TOKEN_URL",
        "https://factory.example.com/api/device-access/github-token",
    )
    monkeypatch.setenv("FACTORY_GITHUB_CAPABILITY", "a.super-secret")
    with patch("urllib.request.urlopen", side_effect=OSError("offline")):
        assert _helper().main(["git-credential-factory", "get"]) == 1
    captured = capsys.readouterr()
    assert "super-secret" not in captured.err
    assert "ghs_" not in captured.out
    assert "Factory could not issue GitHub access" in captured.err


def test_a_permission_failure_detail_reaches_git_without_leaking_secrets(monkeypatch, capsys):
    import urllib.error

    url = "https://factory.example.com/api/device-access/github-token"
    monkeypatch.setenv("FACTORY_GITHUB_TOKEN_URL", url)
    monkeypatch.setenv("FACTORY_GITHUB_CAPABILITY", "a.super-secret")
    detail = "The GitHub App installation is missing required permissions: Actions (write)."
    rejected = urllib.error.HTTPError(
        url, 409, "Conflict", None, io.BytesIO(json.dumps({"detail": detail}).encode("utf-8"))
    )
    with patch("urllib.request.urlopen", side_effect=rejected):
        assert _helper().main(["git-credential-factory", "get"]) == 1
    captured = capsys.readouterr()
    assert "Actions (write)" in captured.err
    assert captured.out == ""
    assert "super-secret" not in captured.err + captured.out
    assert "ghs_" not in captured.out


@pytest.mark.parametrize("operation", ["store", "erase"])
def test_git_only_asks_for_credentials_on_get(monkeypatch, capsys, operation):
    monkeypatch.setenv("FACTORY_GITHUB_TOKEN_URL", "https://factory.example.com/x")
    monkeypatch.setenv("FACTORY_GITHUB_CAPABILITY", "a.b")
    assert _helper().main(["git-credential-factory", operation]) == 0
    assert capsys.readouterr().out == ""
