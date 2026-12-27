"""Factory Backend forwards deployment requests over authenticated HTTP without Modal RPCs."""

from unittest.mock import Mock, patch

from fastapi import HTTPException
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient
import httpx
import pytest

from sandbox._deployment_forwarding import forward_deployment
from sandbox._auth import check_authentication
from sandbox.deployments._api import router as dashboard_deploy_router
from sandbox.docs_deploy import docs_deploy_router


@pytest.fixture(autouse=True)
def credentials(monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "password")
    monkeypatch.setenv("DEPLOYMENT_BACKEND_URL", "http://deployment-backend-api:8000")


def test_forwarding_uses_private_origin_and_shared_authentication():
    response = Mock(is_success=True, json=lambda: {"deploy": None})
    with patch("sandbox._deployment_forwarding.httpx.request", return_value=response) as request:
        assert forward_deployment("/api/dashboard/deploy") == {"deploy": None}
    assert request.call_args.args == ("GET", "http://deployment-backend-api:8000/api/dashboard/deploy")
    assert request.call_args.kwargs["auth"] == ("operator", "password")


def test_forwarding_reaches_a_configured_host_loopback_origin(monkeypatch):
    # Issue #880 (S1): a host-service Deployment Backend is reached by configuration, not by its Docker name.
    monkeypatch.setenv("DEPLOYMENT_BACKEND_URL", "http://127.0.0.1:18001/")
    response = Mock(is_success=True, json=lambda: {"deploy": None})
    with patch("sandbox._deployment_forwarding.httpx.request", return_value=response) as request:
        assert forward_deployment("/api/dashboard/deploy") == {"deploy": None}
    assert request.call_args.args == ("GET", "http://127.0.0.1:18001/api/dashboard/deploy")


def test_a_blank_deployment_backend_url_forwards_to_the_default(monkeypatch):
    # A blank value is unset (issue #880, S1), so forwarding uses the default origin instead of refusing it.
    monkeypatch.setenv("DEPLOYMENT_BACKEND_URL", "")
    response = Mock(is_success=True, json=lambda: {"deploy": None})
    with patch("sandbox._deployment_forwarding.httpx.request", return_value=response) as request:
        assert forward_deployment("/api/dashboard/deploy") == {"deploy": None}
    assert request.call_args.args == ("GET", "http://deployment-backend-api:8000/api/dashboard/deploy")


def test_conflict_is_preserved_for_public_callers():
    response = Mock(is_success=False, status_code=409, json=lambda: {"detail": "Recovery required"})
    with patch("sandbox._deployment_forwarding.httpx.request", return_value=response):
        with pytest.raises(HTTPException) as error:
            forward_deployment("/api/docs/deploy", method="POST")
    assert (error.value.status_code, error.value.detail) == (409, "Recovery required")


def test_transport_error_does_not_expose_upstream_credentials():
    with patch("sandbox._deployment_forwarding.httpx.request", side_effect=httpx.ConnectError("private-token")):
        with pytest.raises(HTTPException) as error:
            forward_deployment("/api/docs/deploy")
    assert error.value.status_code == 502
    assert "private-token" not in str(error.value.detail)


@pytest.mark.parametrize("path", ["/api/docs/deploy/../secret", "/api/internal/state", "/api/docs/deploy?token=value"])
def test_forwarding_rejects_invalid_paths_before_transport(path):
    with patch("sandbox._deployment_forwarding.httpx.request") as request:
        with pytest.raises(HTTPException) as error:
            forward_deployment(path)
    assert error.value.status_code == 400
    request.assert_not_called()


def test_local_factory_without_deployment_backend_says_no_factory_host(monkeypatch):
    monkeypatch.setenv("FACTORY_LOCAL_FACTORY", "1")
    monkeypatch.delenv("DEPLOYMENT_BACKEND_URL")
    with patch("sandbox._deployment_forwarding.httpx.request") as request:
        with pytest.raises(HTTPException) as error:
            forward_deployment("/api/dashboard/deploy", method="POST")
    assert error.value.status_code == 503
    assert "No Factory Host configured" in error.value.detail
    request.assert_not_called()


def test_local_factory_with_a_configured_deployment_backend_still_forwards(monkeypatch):
    monkeypatch.setenv("FACTORY_LOCAL_FACTORY", "1")
    response = Mock(is_success=True, json=lambda: {"deploy": None})
    with patch("sandbox._deployment_forwarding.httpx.request", return_value=response) as request:
        assert forward_deployment("/api/dashboard/deploy") == {"deploy": None}
    request.assert_called_once()


def test_authenticated_deploy_routes_forward_dashboard_and_docs_to_host(monkeypatch):
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    app = FastAPI()
    authenticated = APIRouter(dependencies=[Depends(check_authentication)])
    authenticated.include_router(dashboard_deploy_router)
    authenticated.include_router(docs_deploy_router)
    app.include_router(authenticated)
    client = TestClient(app)
    record = {
        "deploy_id": "deploy-1",
        "status": "queued",
        "current_label": "Queued",
    }
    response = Mock(is_success=True, json=lambda: record)

    with patch("sandbox._deployment_forwarding.httpx.request", return_value=response) as request:
        for path in (
            "/api/dashboard/deploy",
            "/api/docs/deploy",
        ):
            result = client.post(path, auth=("operator", "password"))
            assert result.status_code == 202
            assert result.json()["deploy_id"] == "deploy-1"

    assert [call.args[1] for call in request.call_args_list] == [
        "http://deployment-backend-api:8000/api/dashboard/deploy",
        "http://deployment-backend-api:8000/api/docs/deploy",
    ]


@pytest.mark.parametrize(
    "path",
    ("/api/dashboard/deploy", "/api/docs/deploy"),
)
def test_unconfigured_local_factory_deploy_routes_keep_503(path, monkeypatch):
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    monkeypatch.setenv("FACTORY_LOCAL_FACTORY", "1")
    monkeypatch.delenv("DEPLOYMENT_BACKEND_URL", raising=False)
    app = FastAPI()
    authenticated = APIRouter(dependencies=[Depends(check_authentication)])
    authenticated.include_router(dashboard_deploy_router)
    authenticated.include_router(docs_deploy_router)
    app.include_router(authenticated)

    with patch("sandbox._deployment_forwarding.httpx.request") as request:
        response = TestClient(app).post(path, auth=("operator", "password"))
    assert response.status_code == 503
    assert "No Factory Host configured" in response.json()["detail"]
    request.assert_not_called()
