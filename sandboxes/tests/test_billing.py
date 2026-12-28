"""Modal-reported usage, workspace identity, partial failures, and API access contracts."""

from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
import pytest

from sandbox import billing
from sandbox.deployments._admission import is_read_only_http_request
from sandbox.web import app

pytestmark = pytest.mark.slow_sandbox


class Clock(datetime):
    current = datetime(2026, 11, 30, 6, tzinfo=timezone.utc)

    @classmethod
    def now(cls, tz=None):
        return cls.current


def summary(metered=Decimal("15.16472681"), credits=Decimal("-14.80"), **extra):
    start, end = billing._cycle(Clock.current)
    return SimpleNamespace(
        start=datetime.fromisoformat(start),
        end=datetime.fromisoformat(end),
        metered_cost=metered,
        billed_cost=Decimal("0"),
        adjustments={
            "Credits": credits,
            "Free Storage": Decimal("-5"),
            "Network Egress Allowance": Decimal("-10"),
            **extra,
        },
    )


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    Clock.current = datetime(2026, 11, 30, 6, tzinfo=timezone.utc)
    monkeypatch.setattr(billing, "datetime", Clock)
    monkeypatch.setattr(
        billing, "load_profiles_config", lambda: {"a": {}, "b": {}, "c": {}}
    )
    monkeypatch.setattr(billing, "get_active_profile_name", lambda: "a")
    billing._LAST_GOOD.clear()
    billing._PROFILE_WORKSPACES.clear()
    yield
    billing._LAST_GOOD.clear()
    billing._PROFILE_WORKSPACES.clear()


def configure(monkeypatch, names, summaries=None):
    clients = {name: object() for name in names}
    workspaces = {
        name: SimpleNamespace(
            name=workspace,
            hydrate=MagicMock(),
            billing=SimpleNamespace(
                summary=MagicMock(return_value=(summaries or {}).get(name, summary())),
            ),
        )
        for name, workspace in names.items()
    }
    # The unnamed default target reaches the resolver as None; the fake maps it to the "default" entry.
    monkeypatch.setattr(billing, "get_client_for_profile", lambda name: clients["default" if name is None else name])
    lookup = {clients[name]: workspaces[name] for name in names}
    monkeypatch.setattr(
        billing.modal.Workspace, "from_context", lambda *, client: lookup[client]
    )
    return clients, workspaces


@pytest.mark.parametrize(
    "metered,credits,expected_metered,expected_credits",
    [
        (Decimal("15.16472681"), Decimal("-14.80"), 15.16472681, 14.8),
        (Decimal("0"), Decimal("-0"), 0, 0),
        # No assumed $30 ceiling: real usage beyond the old allowance must still be reported.
        (Decimal("40"), Decimal("-40"), 40, 40),
    ],
)
def test_reports_modal_metered_cost_and_applied_credits(
    monkeypatch,
    metered,
    credits,
    expected_metered,
    expected_credits,
):
    _, workspaces = configure(
        monkeypatch, {"a": "workspace"}, {"a": summary(metered, credits)}
    )
    entry = billing.get_billing_summary("a").workspaces[0]
    assert entry.metered_cost_usd == expected_metered
    assert entry.credits_applied_usd == expected_credits
    assert not entry.stale and entry.error is None
    workspaces["a"].billing.summary.assert_called_once_with("2026-11")


@pytest.mark.parametrize(
    "credits", [None, True, "bad", Decimal("NaN"), Decimal("Infinity"), Decimal("1")]
)
def test_missing_or_invalid_credits_still_reports_usage(monkeypatch, credits):
    configure(monkeypatch, {"a": "workspace"}, {"a": summary(credits=credits)})
    entry = billing.get_billing_summary("a").workspaces[0]
    assert entry.credits_applied_usd is None
    assert entry.metered_cost_usd == 15.16472681
    assert entry.error is None and not entry.stale


def test_missing_credits_is_not_zero(monkeypatch):
    missing = summary()
    del missing.adjustments["Credits"]
    configure(monkeypatch, {"a": "workspace"}, {"a": missing})
    assert billing.get_billing_summary("a").workspaces[0].credits_applied_usd is None


@pytest.mark.parametrize(
    "metered", [None, True, "bad", Decimal("NaN"), Decimal("Infinity"), Decimal("-1")]
)
def test_invalid_metered_cost_still_reports_credits(monkeypatch, metered):
    configure(monkeypatch, {"a": "workspace"}, {"a": summary(metered=metered)})
    entry = billing.get_billing_summary("a").workspaces[0]
    assert entry.metered_cost_usd is None
    assert entry.credits_applied_usd == 14.8
    assert entry.error is None


def test_all_profiles_deduplicates_workspace_and_preserves_labels(monkeypatch):
    _, workspaces = configure(monkeypatch, {"a": "shared", "b": "shared", "c": "other"})
    result = billing.get_billing_summary("all")
    assert len(result.workspaces) == 2
    assert result.workspaces[0].profiles == ["a", "b"]
    assert result.workspaces[1].profiles == ["c"]
    workspaces["a"].billing.summary.assert_called_once()
    workspaces["b"].billing.summary.assert_not_called()


def test_tries_other_credentials_for_same_workspace(monkeypatch):
    _, workspaces = configure(monkeypatch, {"a": "shared", "b": "shared", "c": "other"})
    workspaces["a"].billing.summary.side_effect = PermissionError("private details")
    result = billing.get_billing_summary("all")
    assert result.workspaces[0].metered_cost_usd == 15.16472681
    workspaces["b"].billing.summary.assert_called_once()


def test_partial_failure_does_not_hide_other_workspaces(monkeypatch):
    _, workspaces = configure(monkeypatch, {"a": "shared", "b": "shared", "c": "other"})
    workspaces["c"].hydrate.side_effect = RuntimeError(
        "token_secret should never be returned"
    )
    result = billing.get_billing_summary("all")
    assert len(result.workspaces) == 2
    assert result.workspaces[0].metered_cost_usd == 15.16472681
    assert result.workspaces[1].workspace_name is None
    assert result.workspaces[1].profiles == ["c"]
    assert "token_secret" not in result.model_dump_json()


def test_read_failure_retains_only_same_workspace_month_last_good(monkeypatch):
    _, workspaces = configure(monkeypatch, {"a": "workspace"})
    before = billing.get_billing_summary("a").workspaces[0]
    workspaces["a"].billing.summary.side_effect = PermissionError()
    stale = billing.get_billing_summary("a").workspaces[0]
    assert stale.stale and stale.error
    assert stale.fetched_at == before.fetched_at
    assert stale.metered_cost_usd == before.metered_cost_usd
    assert stale.credits_applied_usd == before.credits_applied_usd
    Clock.current = datetime(2026, 12, 1, tzinfo=timezone.utc)
    new_month = billing.get_billing_summary("a").workspaces[0]
    assert new_month.metered_cost_usd is None and not new_month.stale
    assert new_month.cycle_end.startswith("2027-01-01")


def test_hydration_failure_can_use_identity_from_same_client(monkeypatch):
    _, workspaces = configure(monkeypatch, {"a": "workspace"})
    billing.get_billing_summary("a")
    workspaces["a"].hydrate.side_effect = RuntimeError()
    assert billing.get_billing_summary("a").workspaces[0].stale


def test_changed_credentials_never_select_previous_workspace_cache(monkeypatch):
    configure(monkeypatch, {"a": "old-workspace"})
    billing.get_billing_summary("a")
    _, workspaces = configure(monkeypatch, {"a": "new-workspace"})
    workspaces["a"].hydrate.side_effect = RuntimeError()
    entry = billing.get_billing_summary("a").workspaces[0]
    assert entry.workspace_name is None and entry.metered_cost_usd is None


def test_invalid_current_data_replaces_old_usage(monkeypatch):
    _, workspaces = configure(monkeypatch, {"a": "workspace"})
    billing.get_billing_summary("a")
    workspaces["a"].billing.summary.return_value = summary(Decimal("-1"), Decimal("5"))
    entry = billing.get_billing_summary("a").workspaces[0]
    assert entry.metered_cost_usd is None and entry.credits_applied_usd is None
    assert not entry.stale
    workspaces["a"].billing.summary.side_effect = RuntimeError()
    assert billing.get_billing_summary("a").workspaces[0].metered_cost_usd is None


def test_wrong_period_is_unavailable(monkeypatch):
    wrong_period = summary()
    wrong_period.start = datetime(2026, 10, 1, tzinfo=timezone.utc)
    configure(monkeypatch, {"a": "workspace"}, {"a": wrong_period})
    entry = billing.get_billing_summary("a").workspaces[0]
    assert entry.metered_cost_usd is None and entry.credits_applied_usd is None
    assert entry.error and not entry.stale


def test_default_profile_name_is_passed_explicitly(monkeypatch):
    monkeypatch.setattr(
        billing, "load_profiles_config", lambda: {"default": {}, "a": {}}
    )
    configure(monkeypatch, {"default": "default-workspace", "a": "active-workspace"})
    assert (
        billing.get_billing_summary("default").workspaces[0].workspace_name
        == "default-workspace"
    )


def test_environment_credentials_work_without_configured_profiles(monkeypatch):
    monkeypatch.setattr(billing, "load_profiles_config", lambda: {})
    monkeypatch.setattr(billing, "get_active_profile_name", lambda: None)
    configure(monkeypatch, {"default": "env-workspace"})
    assert (
        billing.get_billing_summary("all").workspaces[0].workspace_name
        == "env-workspace"
    )


def test_endpoint_auth_profile_validation_and_read_only_admission(monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "admin")
    monkeypatch.setenv("WEB_UI_PASSWORD", "password")
    configure(monkeypatch, {"a": "workspace"})
    client = TestClient(app)
    assert client.get("/api/billing/summary").status_code == 401
    response = client.get("/api/billing/summary?profile=a", auth=("admin", "password"))
    assert response.status_code == 200
    workspace = response.json()["workspaces"][0]
    assert workspace["metered_cost_usd"] == 15.16472681
    assert workspace["credits_applied_usd"] == 14.8
    # The endpoint must never return an assumed allowance or a remaining balance.
    assert "allowance_usd" not in workspace
    assert "estimated_remaining_usd" not in workspace
    assert (
        client.get(
            "/api/billing/summary?profile=typo", auth=("admin", "password")
        ).status_code
        == 400
    )
    assert is_read_only_http_request("GET", "/api/billing/summary")
    assert not is_read_only_http_request("POST", "/api/billing/summary")
