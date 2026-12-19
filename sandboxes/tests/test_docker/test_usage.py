"""Docker Cloud usage billing adapter, saved snapshots, and routes."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sandbox.docker import _billing, _usage, _usage_routes
from sandbox.docker._errors import DockerAuthError
from sandbox.provider_snapshots import ProviderSnapshotStore

pytestmark = pytest.mark.slow_sandbox


def _payload() -> dict:
    return {
        "accountName": "octocat",
        "credits": [
            {
                "balanceKey": "compute",
                "name": "Compute credit",
                "remaining": "12.50",
                "currency": "USD",
                "booked": "15.00",
                "applied": "1.25",
            },
            {
                "balanceKey": "promo",
                "name": "Promo credit",
                "remaining": "3.00",
                "currency": "EUR",
            },
        ],
        "nextBill": {
            "currency": "USD",
            "usageTotal": "15.1647",
            "creditsApplied": "1.25",
            "periodStart": "2026-12-01T00:00:00Z",
            "periodEnd": "2027-01-01T00:00:00Z",
            "subtotal": "15.16",
            "total": "13.91",
        },
    }


def _response(payload: dict | None = None, status: int = 200) -> tuple[int, bytes]:
    body = json.dumps(_payload() if payload is None else payload).encode()
    return status, body


class BillingTransport:
    def __init__(self, responses: list[tuple[int, bytes]] | None = None):
        self.responses = list(responses or [_response()])
        self.calls: list[tuple[str, dict[str, str], bytes]] = []
        self.error: Exception | None = None

    def __call__(self, url, headers, body):
        self.calls.append((url, dict(headers), body))
        if self.error is not None:
            raise self.error
        return self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]


def _service(tmp_path, *, connection, transport, clock=None, token=lambda: "token-1"):
    store = ProviderSnapshotStore(tmp_path / "factory.db")
    factory = lambda value: _billing.DockerBillingClient(value, transport=transport)
    return _usage.DockerUsageService(
        store,
        lambda: connection,
        token,
        billing_factory=factory,
        clock=clock or (lambda: "2026-12-18T10:00:00+00:00"),
    )


def test_billing_client_requests_the_console_service_and_keeps_balances_separate():
    transport = BillingTransport()
    client = _billing.DockerBillingClient("token-1", transport=transport)

    summary = client.summary()

    url, headers, body = transport.calls[0]
    assert url == "https://sandboxes.docker.com/api/platform.v1.BillingService/GetBillingSummary"
    assert headers["Authorization"] == "Bearer token-1"
    assert headers["Content-Type"] == "application/json"
    assert headers["Accept"] == "application/json"
    assert headers["Connect-Protocol-Version"] == "1"
    assert body == b"{}"
    assert "account_name" not in summary
    assert summary["currency"] == "USD"
    assert summary["recorded_usage"] == 15.1647
    assert summary["credits_applied"] == 1.25
    assert summary["period_start"] == "2026-12-01T00:00:00Z"
    assert summary["period_end"] == "2027-01-01T00:00:00Z"
    assert summary["credit_balances"] == [
        {"balance_key": "compute", "name": "Compute credit", "remaining": 12.5, "currency": "USD"},
        {"balance_key": "promo", "name": "Promo credit", "remaining": 3.0, "currency": "EUR"},
    ]


def test_billing_summary_keeps_missing_and_invalid_figures_unavailable():
    summary = _billing.summarize_billing(
        {
            "accountName": "octocat",
            "credits": [{"balanceKey": "compute", "remaining": "NaN", "currency": "USD"}],
            "nextBill": {
                "usageTotal": "",
                "creditsApplied": "-2",
                "periodStart": "not-a-date",
                "periodEnd": "2027-01-01T00:00:00Z",
            },
        }
    )

    assert summary["recorded_usage"] is None
    assert summary["credits_applied"] is None
    assert summary["currency"] is None
    assert summary["period_start"] is None
    assert summary["period_end"] == "2027-01-01T00:00:00Z"
    assert summary["credit_balances"] == [
        {"balance_key": "compute", "name": None, "remaining": None, "currency": "USD"}
    ]
    assert _billing.summarize_billing({})["credit_balances"] == []


@pytest.mark.parametrize(
    "value",
    ["not-a-date", "2026-12-01", "2026-12-01T00:00:00", "2026-13-40T00:00:00Z"],
)
def test_billing_summary_marks_invalid_billing_dates_unavailable(value):
    summary = _billing.summarize_billing(
        {"nextBill": {"periodStart": value, "periodEnd": "2027-01-01T00:00:00Z"}}
    )

    assert summary["period_start"] is None
    assert summary["period_end"] == "2027-01-01T00:00:00Z"


def test_billing_summary_normalizes_valid_billing_dates_to_utc():
    summary = _billing.summarize_billing(
        {
            "nextBill": {
                "periodStart": "2026-12-01T05:30:00+05:30",
                "periodEnd": "2027-01-01T00:00:00Z",
            }
        }
    )

    assert summary["period_start"] == "2026-12-01T00:00:00Z"
    assert summary["period_end"] == "2027-01-01T00:00:00Z"


def test_billing_summary_rejects_decimals_that_overflow_float():
    summary = _billing.summarize_billing(
        {
            "nextBill": {"usageTotal": "1e400", "creditsApplied": "1e400"},
            "credits": [{"balanceKey": "compute", "remaining": "1e400", "currency": "USD"}],
        }
    )

    assert summary["recorded_usage"] is None
    assert summary["credits_applied"] is None
    assert summary["credit_balances"] == [
        {"balance_key": "compute", "name": None, "remaining": None, "currency": "USD"}
    ]


def test_billing_summary_keeps_every_reported_credit_balance():
    summary = _billing.summarize_billing(
        {
            "credits": [
                {
                    "balanceKey": f"balance-{index}",
                    "name": f"Balance {index}",
                    "remaining": str(index),
                    "currency": "USD",
                }
                for index in range(25)
            ]
        }
    )

    assert len(summary["credit_balances"]) == 25
    assert summary["credit_balances"][0] == {
        "balance_key": "balance-0",
        "name": "Balance 0",
        "remaining": 0.0,
        "currency": "USD",
    }
    assert summary["credit_balances"][-1] == {
        "balance_key": "balance-24",
        "name": "Balance 24",
        "remaining": 24.0,
        "currency": "USD",
    }


@pytest.mark.parametrize(
    ("status", "message"),
    [
        (401, "Docker refused billing access"),
        (403, "Docker refused billing access"),
        (404, "not available for this account"),
        (500, "temporarily unavailable"),
        (429, "temporarily unavailable"),
    ],
)
def test_billing_client_maps_failures_to_safe_messages(status, message):
    token = "secret-token-value"
    transport = BillingTransport([(status, b'{"message":"private upstream detail"}')])
    with pytest.raises(_billing.BillingError) as caught:
        _billing.DockerBillingClient(token, transport=transport).summary()
    assert message in str(caught.value)
    assert token not in str(caught.value)
    assert "private upstream" not in str(caught.value)


def test_billing_client_handles_transport_auth_and_unreadable_replies():
    transport = BillingTransport()
    transport.error = _billing.BillingError("Docker Cloud billing could not be reached. Try Refresh.")
    with pytest.raises(_billing.BillingError, match="could not be reached"):
        _billing.DockerBillingClient("token", transport=transport).summary()

    with pytest.raises(_billing.BillingError, match="unreadable"):
        _billing.DockerBillingClient("token", transport=BillingTransport([(200, b"not-json")])).summary()

    def rejected():
        raise DockerAuthError("The Docker Connection expired. Sign in with Docker again.")

    with pytest.raises(_billing.BillingError, match="expired"):
        _billing.DockerBillingClient(rejected, transport=BillingTransport()).summary()

    with pytest.raises(_billing.BillingError, match="missing"):
        _billing.DockerBillingClient("", transport=BillingTransport()).summary()


def test_saved_snapshot_is_titled_with_the_connection_account(tmp_path):
    connection = SimpleNamespace(account="saved-connection-account")
    transport = BillingTransport([_response({**_payload(), "accountName": "billing-payload-account"})])
    service = _service(tmp_path, connection=connection, transport=transport)

    refreshed = service.refresh()

    assert refreshed["account_name"] == "saved-connection-account"
    assert "account_name" not in refreshed["data"]
    saved = service.snapshot()
    assert saved["account_name"] == "saved-connection-account"
    assert "account_name" not in saved["data"]


def test_snapshot_read_never_calls_docker_or_the_token_source(tmp_path):
    connection = SimpleNamespace(account="octocat")

    def fail(*args, **kwargs):
        raise AssertionError("a saved read must not call Docker or the token source")

    transport = BillingTransport()
    transport.error = AssertionError("unexpected billing call")
    service = _usage.DockerUsageService(
        ProviderSnapshotStore(tmp_path / "factory.db"),
        lambda: connection,
        fail,
        billing_factory=lambda token: fail(token),
    )

    saved = service.snapshot()

    assert saved == {
        "connected": True,
        "account_name": "octocat",
        "available": False,
        "data": None,
        "refreshed_at": None,
        "attempted_at": None,
        "error": None,
    }

    service.connection = lambda: None
    assert service.snapshot() == {
        "connected": False,
        "account_name": None,
        "available": False,
        "data": None,
        "refreshed_at": None,
        "attempted_at": None,
        "error": None,
    }


def test_refresh_contacts_docker_once_and_reads_use_the_saved_snapshot(tmp_path):
    connection = SimpleNamespace(account="octocat")
    transport = BillingTransport()
    clock = ["2026-12-18T10:00:00+00:00"]
    service = _service(tmp_path, connection=connection, transport=transport, clock=lambda: clock[0])

    refreshed = service.refresh()

    assert len(transport.calls) == 1
    assert refreshed["connected"] is True
    assert refreshed["available"] is True
    assert refreshed["data"]["recorded_usage"] == 15.1647
    assert refreshed["data"]["credits_applied"] == 1.25
    assert refreshed["data"]["credit_balances"][0]["remaining"] == 12.5
    assert refreshed["refreshed_at"] == "2026-12-18T10:00:00+00:00"
    assert refreshed["attempted_at"] == refreshed["refreshed_at"]
    assert refreshed["error"] is None

    again = service.snapshot()
    assert again["data"] == refreshed["data"]
    assert again["refreshed_at"] == refreshed["refreshed_at"]
    assert len(transport.calls) == 1

    # The saved snapshot survives a new service instance and browser/backend restart.
    restarted = _service(tmp_path, connection=connection, transport=transport, clock=lambda: clock[0])
    assert restarted.snapshot()["data"] == refreshed["data"]
    assert len(transport.calls) == 1


def test_failed_refresh_retains_last_success_and_accounts_never_share_snapshots(tmp_path):
    connection = SimpleNamespace(account="octocat")
    transport = BillingTransport(
        [
            _response(),
            (503, b'{"message":"upstream down"}'),
            _response({"accountName": "other", "nextBill": {"usageTotal": "4.00", "currency": "USD"}}),
        ]
    )
    times = iter(
        [
            "2026-12-18T10:00:00+00:00",
            "2026-12-18T10:05:00+00:00",
            "2026-12-18T10:06:00+00:00",
        ]
    )
    service = _service(tmp_path, connection=connection, transport=transport, clock=lambda: next(times))

    first = service.refresh()
    failed = service.refresh()

    assert failed["available"] is True
    assert failed["data"] == first["data"]
    assert failed["refreshed_at"] == first["refreshed_at"]
    assert failed["attempted_at"] == "2026-12-18T10:05:00+00:00"
    assert "temporarily unavailable" in failed["error"]
    assert len(transport.calls) == 2

    connection.account = "someone-else"
    other_saved = service.snapshot()
    assert other_saved["account_name"] == "someone-else"
    assert other_saved["available"] is False
    assert other_saved["data"] is None

    other_refreshed = service.refresh()
    assert other_refreshed["data"]["recorded_usage"] == 4.0
    assert len(transport.calls) == 3

    connection.account = "octocat"
    assert service.snapshot()["data"] == first["data"]


def test_refresh_requires_a_connection_and_uses_the_current_token(tmp_path):
    connection = SimpleNamespace(account="octocat")
    transport = BillingTransport()
    service = _service(
        tmp_path,
        connection=connection,
        transport=transport,
        token=lambda: "refreshed-token",
    )

    service.refresh()
    assert transport.calls[0][1]["Authorization"] == "Bearer refreshed-token"

    service.connection = lambda: None
    with pytest.raises(_usage.DockerUsageError) as caught:
        service.refresh()
    assert caught.value.status == 401


def test_token_failure_is_saved_as_a_safe_refresh_error(tmp_path):
    connection = SimpleNamespace(account="octocat")
    transport = BillingTransport()
    service = _service(
        tmp_path,
        connection=connection,
        transport=transport,
        token=lambda: (_ for _ in ()).throw(DockerAuthError("The Docker Connection expired. Sign in with Docker again.")),
    )

    failed = service.refresh()

    assert failed["available"] is False
    assert failed["error"] == "The Docker Connection expired. Sign in with Docker again."
    assert transport.calls == []


def test_usage_routes_read_saved_and_refresh_only_on_post():
    calls: list[str] = []

    class Usage:
        def snapshot(self):
            calls.append("read")
            return {"connected": True, "available": False, "data": None, "error": None}

        def refresh(self):
            calls.append("refresh")
            return {"connected": True, "available": True, "data": {"recorded_usage": 1.0}, "error": None}

    app = FastAPI()
    app.include_router(_usage_routes.create_router(lambda: Usage()))
    client = TestClient(app)

    assert client.get("/api/docker-usage").json()["available"] is False
    assert client.post("/api/docker-usage/refresh").json()["data"]["recorded_usage"] == 1.0
    assert calls == ["read", "refresh"]


def test_usage_refresh_route_reports_a_disconnected_docker_connection():
    class Usage:
        def snapshot(self):
            return {"connected": False, "available": False, "data": None, "error": None}

        def refresh(self):
            raise _usage.DockerUsageError("Docker is not connected.", status=401)

    app = FastAPI()
    app.include_router(_usage_routes.create_router(lambda: Usage()))
    response = TestClient(app).post("/api/docker-usage/refresh")

    assert response.status_code == 401
    assert response.json()["detail"] == "Docker is not connected."
    assert response.headers["cache-control"] == "no-store"


def test_docker_usage_is_registered_and_its_saved_read_is_allowed_during_maintenance():
    from sandbox.deployments._admission import is_read_only_http_request
    from sandbox.web import app

    paths = app.openapi()["paths"]
    assert "get" in paths["/api/docker-usage"]
    assert "post" in paths["/api/docker-usage/refresh"]
    assert is_read_only_http_request("GET", "/api/docker-usage")
    assert not is_read_only_http_request("POST", "/api/docker-usage/refresh")
    assert not is_read_only_http_request("POST", "/api/docker-usage")
