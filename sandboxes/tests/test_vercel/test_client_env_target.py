"""Build variables scoped to production or preview (ADR 0203; issue #765, acceptance criterion 6)."""

from __future__ import annotations

import pytest

from sandbox.vercel._client import VercelApi

COMMIT = "b" * 40
URL = "https://api.vercel.com/v10/projects/prj-dashboard/env?upsert=true"


class FakeTransport:
    """Records each Vercel REST request and answers with an accepted variable."""

    def __init__(self):
        self.calls: list[dict] = []

    def __call__(self, method, url, *, json=None, headers=None):
        self.calls.append({"method": method, "url": url, "json": json})
        return 200, {"key": "NEXT_PUBLIC_DASHBOARD_COMMIT"}


def test_a_build_variable_defaults_to_the_production_scope_unchanged():
    transport = FakeTransport()

    VercelApi("token", transport=transport).set_project_env("prj-dashboard", "NEXT_PUBLIC_DASHBOARD_COMMIT", COMMIT)

    assert transport.calls == [{
        "method": "POST",
        "url": URL,
        "json": {"key": "NEXT_PUBLIC_DASHBOARD_COMMIT", "value": COMMIT, "type": "plain", "target": ["production"]},
    }]


def test_a_preview_scoped_variable_is_written_only_to_the_preview_target():
    transport = FakeTransport()

    VercelApi("token", transport=transport).set_project_env(
        "prj-dashboard", "NEXT_PUBLIC_FACTORY_HOST_API_ORIGIN", "https://preview-api.apps.example.test",
        target="preview",
    )

    call = transport.calls[0]
    assert call["url"] == URL
    assert call["json"] == {
        "key": "NEXT_PUBLIC_FACTORY_HOST_API_ORIGIN",
        "value": "https://preview-api.apps.example.test",
        "type": "plain",
        "target": ["preview"],
    }


@pytest.mark.parametrize("target", ["development", "Preview", "", "staging"])
def test_an_unknown_scope_is_refused_before_any_request_is_sent(target):
    transport = FakeTransport()

    with pytest.raises(ValueError):
        VercelApi("token", transport=transport).set_project_env("prj-dashboard", "KEY", "value", target=target)

    assert transport.calls == []
