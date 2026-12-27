"""Image workflow dispatch, polling, failure and timeout raise named errors; infra t3-host prints one line.

Issue #1007: `infra t3-host` printed a traceback when the GitHub Actions image workflow failed, timed out,
or could not be polled. Offline contracts only: every GitHub call is an httpx.MockTransport response.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest

from sandbox import t3_host_deploy
from sandbox.deployments import _ghcr
from sandbox.deployments._artifact_resolution import check_build_wait
from sandbox.deployments._ghcr import ensure_stack_images
from sandbox.deployments._progress import WaitingCheckpoint
from sandbox.deployments._workflow import (
    WorkflowDispatchError,
    WorkflowPollingError,
    WorkflowRunFailedError,
    WorkflowTimeoutError,
    dispatch_workflow,
    find_workflow_run_once,
    wait_for_workflow_run,
)
from sandbox.infra_deploy import VpsSshConfig

ROOT = Path(__file__).resolve().parents[2]
COMMIT = "a" * 40
TOKEN = "ghp_workflow_secret"
RUN_URL = "https://github.com/YoungMahesh/software-factory/actions/runs/77"
DISPATCHED_AT = datetime(2026, 12, 27, tzinfo=timezone.utc)


def _run(status: str = "completed", conclusion: str | None = "failure") -> dict:
    return {
        "id": 77, "status": status, "conclusion": conclusion,
        "created_at": "2099-01-01T00:00:00Z", "html_url": RUN_URL,
    }


def _raise_connect(_request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("connection refused")


def _poll_500(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(500)


def _poll_503(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(503)


def _poll_read_timeout(_request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("timed out")


def _poll_failed_run(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"workflow_runs": [_run()]})


def _poll_json_list(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=[_run()])


def _poll_html(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, text="<html>maintenance</html>", headers={"content-type": "text/html"})


def _poll_runs_not_a_list(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"workflow_runs": "oops"})


def _poll_run_item_not_object(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"workflow_runs": [1]})


def _poll_in_progress(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"workflow_runs": [_run(status="in_progress", conclusion=None)]})


def _refuse_dispatch(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(500, text="dispatch refused")


def _image_handler(*, dispatch=None, poll=None):
    """GHCR answers a pull token and no manifest, so ensure_stack_images dispatches and polls the workflow."""
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            return httpx.Response(200, json={"token": "pull"})
        if request.method == "HEAD":
            return httpx.Response(404)
        if request.method == "POST":
            return dispatch(request) if dispatch else httpx.Response(204)
        if request.method == "GET" and request.url.path.endswith("/runs"):
            return poll(request) if poll else httpx.Response(200, json={"workflow_runs": [_run()]})
        raise AssertionError(f"unexpected request: {request.method} {request.url}")
    return handler


def _clock() -> tuple[dict, object]:
    now = {"t": 0.0}

    def sleep(seconds: float) -> None:
        now["t"] += seconds

    return now, sleep


def _dispatch(client: httpx.Client) -> datetime:
    return dispatch_workflow(
        client, owner="YoungMahesh", repo="software-factory", workflow_file="images.yml",
        inputs={"commit": COMMIT, "stack": "dashboard"}, ref="main", gh_token=TOKEN,
        label="aaaaaaa", log=lambda _message: None,
    )


def _find(client: httpx.Client, run_id: int | None = None) -> dict | None:
    return find_workflow_run_once(
        client, owner="YoungMahesh", repo="software-factory", workflow_file="images.yml",
        gh_token=TOKEN, dispatched_at=DISPATCHED_AT, run_id=run_id,
    )


def test_the_named_errors_keep_the_builtin_bases_that_callers_catch():
    assert issubclass(WorkflowDispatchError, RuntimeError)
    assert issubclass(WorkflowPollingError, RuntimeError)
    assert issubclass(WorkflowRunFailedError, RuntimeError)
    assert issubclass(WorkflowTimeoutError, TimeoutError)


def test_a_dispatch_transport_error_is_a_named_dispatch_error_without_the_token():
    with httpx.Client(transport=httpx.MockTransport(_raise_connect)) as client:
        with pytest.raises(WorkflowDispatchError, match="could not be dispatched \\(ConnectError\\)") as raised:
            _dispatch(client)
    assert isinstance(raised.value.__cause__, httpx.ConnectError)
    assert TOKEN not in str(raised.value)


def test_a_refused_dispatch_names_the_status_and_the_response_body():
    with httpx.Client(transport=httpx.MockTransport(_refuse_dispatch)) as client:
        with pytest.raises(WorkflowDispatchError) as raised:
            _dispatch(client)
    assert str(raised.value) == (
        "Failed dispatching GitHub Actions workflow 'images.yml' (HTTP 500): dispatch refused"
    )


@pytest.mark.parametrize(
    ("poll", "named"),
    [(_poll_503, "(HTTP 503)"), (_poll_read_timeout, "(ReadTimeout)")],
    ids=["http-503", "read-timeout"],
)
def test_a_list_poll_failure_is_a_named_polling_error_without_the_token(poll, named):
    with httpx.Client(transport=httpx.MockTransport(poll)) as client:
        with pytest.raises(WorkflowPollingError, match=r"could not be read") as raised:
            _find(client)
    assert named in str(raised.value)
    assert TOKEN not in str(raised.value)


def test_a_run_id_poll_server_error_is_a_named_polling_error():
    with httpx.Client(transport=httpx.MockTransport(_poll_500)) as client:
        with pytest.raises(WorkflowPollingError, match=r"\(HTTP 500\)"):
            _find(client, run_id=77)


def test_a_run_id_that_is_not_found_still_reports_no_run():
    with httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(404))) as client:
        assert _find(client, run_id=77) is None


@pytest.mark.parametrize("run_id", [None, 77], ids=["run-list", "run-id"])
@pytest.mark.parametrize("answer", [_poll_json_list, _poll_html], ids=["json-list", "html"])
def test_a_200_answer_that_is_not_a_run_object_is_a_named_polling_error(run_id, answer):
    """A 200 JSON list or an HTML page is a polling failure on both lookups, never AttributeError or ValueError."""
    with httpx.Client(transport=httpx.MockTransport(answer)) as client:
        with pytest.raises(WorkflowPollingError, match=r"returned an unexpected body|was not JSON"):
            _find(client, run_id=run_id)


@pytest.mark.parametrize(
    "answer", [_poll_runs_not_a_list, _poll_run_item_not_object], ids=["runs-not-a-list", "run-not-an-object"],
)
def test_a_200_run_list_with_a_malformed_shape_is_a_named_polling_error(answer):
    with httpx.Client(transport=httpx.MockTransport(answer)) as client:
        with pytest.raises(WorkflowPollingError, match="returned a malformed run list"):
            _find(client)


def test_a_failed_run_is_a_named_run_failure_with_the_run_url():
    with httpx.Client(transport=httpx.MockTransport(_poll_failed_run)) as client:
        now, sleep = _clock()
        with pytest.raises(WorkflowRunFailedError) as raised:
            wait_for_workflow_run(
                client, owner="YoungMahesh", repo="software-factory", workflow_file="images.yml",
                commit=COMMIT, dispatched_at=DISPATCHED_AT, gh_token=TOKEN, timeout_secs=5,
                poll_interval=2.0, log=lambda _message: None, sleep_fn=sleep, clock_fn=lambda: now["t"],
            )
    assert str(raised.value) == f"GitHub Actions workflow 'images.yml' failed (failure): {RUN_URL}"


def test_a_poll_failure_during_the_wait_is_raised_as_the_named_error_not_retried():
    with httpx.Client(transport=httpx.MockTransport(_poll_503)) as client:
        now, sleep = _clock()
        with pytest.raises(WorkflowPollingError, match=r"\(HTTP 503\)"):
            wait_for_workflow_run(
                client, owner="YoungMahesh", repo="software-factory", workflow_file="images.yml",
                commit=COMMIT, dispatched_at=DISPATCHED_AT, gh_token=TOKEN, timeout_secs=5,
                poll_interval=2.0, log=lambda _message: None, sleep_fn=sleep, clock_fn=lambda: now["t"],
            )


def test_an_elapsed_wait_is_a_named_timeout_under_a_fake_clock():
    with httpx.Client(transport=httpx.MockTransport(_poll_in_progress)) as client:
        now, sleep = _clock()
        with pytest.raises(WorkflowTimeoutError, match="Timed out after 5s waiting for images.yml run for aaaaaaa"):
            wait_for_workflow_run(
                client, owner="YoungMahesh", repo="software-factory", workflow_file="images.yml",
                commit=COMMIT, dispatched_at=DISPATCHED_AT, gh_token=TOKEN, timeout_secs=5,
                poll_interval=2.0, log=lambda _message: None, sleep_fn=sleep, clock_fn=lambda: now["t"],
            )


@pytest.mark.parametrize(
    "poll",
    [_poll_500, _raise_connect],
    ids=["http-500", "connect-error"],
)
def test_a_refresh_poll_failure_keeps_the_build_waiting_with_the_named_error(poll):
    """Explicit Refresh build status reports a poll failure as waiting, never as a raw traceback."""
    plan = {"owner": "Acme", "repo": "software-factory", "commit": COMMIT,
            "components": {"factory-backend": {"name": "factory-backend"}}}
    checkpoint = WaitingCheckpoint.create(
        wait_kind="build", kind="dashboard", stack="factory", commit=COMMIT, plan=plan,
        workflow_file="images.yml", workflow_run_id=77, provider_state="in_progress",
        workflow_dispatched_at="2026-12-27T00:00:00+00:00",
    )
    with httpx.Client(transport=httpx.MockTransport(poll)) as client:
        outcome, updated, resolution = check_build_wait(checkpoint, gh_token=TOKEN, env={}, http_client=client)
    assert (outcome, resolution) == ("waiting", None)
    assert updated.error.startswith("Could not refresh GitHub build status:")
    assert TOKEN not in updated.error


def _run_main(monkeypatch, workflow_handler, *, token_source: str = "process-env"):
    """Runs infra t3-host through the real token selection and image path; only the GitHub transport is offline.

    token_source places GH_TOKEN in the process environment or in the dotenv file, the two places
    resolve_or_build_stack_images reads it from in production.
    """
    monkeypatch.delenv("GHCR_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    dotenv = {"APPS_BASE_DOMAIN": "apps.example"}
    if token_source == "process-env":
        monkeypatch.setenv("GH_TOKEN", TOKEN)
    else:
        dotenv["GH_TOKEN"] = TOKEN
    now, sleep = _clock()

    def ensure_stack_images_offline(stack, commit, **kwargs):
        with httpx.Client(transport=httpx.MockTransport(workflow_handler)) as client:
            return ensure_stack_images(
                stack, commit, http_client=client, timeout_secs=5, poll_interval=2.0,
                clock_fn=lambda: now["t"], sleep_fn=sleep, **kwargs,
            )

    # resolve_or_build_stack_images leaves the workflow out while pytest is loaded; this run lifts that guard
    # only, so the production token selection and the image path run against the offline transport.
    guard_free_modules = {name: module for name, module in sys.modules.items() if name != "pytest"}
    monkeypatch.setattr(_ghcr, "ensure_stack_images", ensure_stack_images_offline)
    monkeypatch.setattr(_ghcr, "sys", SimpleNamespace(modules=guard_free_modules))
    config = VpsSshConfig(host="host.example", user="root", port=22, key_path=Path("/key"), remote_dir="/root")
    with (
        patch.object(t3_host_deploy, "resolve_factory_root", return_value=ROOT),
        patch.object(t3_host_deploy, "parse_env_file", return_value=dotenv),
        patch.object(t3_host_deploy, "resolve_vps_ssh_config", return_value=config),
        patch.object(t3_host_deploy, "check_ssh_connection", return_value=(True, "ok")),
        patch.object(t3_host_deploy, "check_remote_docker", return_value=(True, "ok")),
        patch.object(t3_host_deploy, "caddy_preflight", return_value=None),
        patch.object(t3_host_deploy, "_sync_sources", return_value=True) as sync,
    ):
        code = t3_host_deploy.main(["--host", "host.example", "--commit", COMMIT])
    return code, sync


@pytest.mark.parametrize(
    ("workflow_handler", "expected"),
    [
        (_image_handler(dispatch=_refuse_dispatch),
         "Failed dispatching GitHub Actions workflow 'images.yml' (HTTP 500)"),
        (_image_handler(dispatch=_raise_connect),
         "could not be dispatched (ConnectError)"),
        (_image_handler(poll=_poll_failed_run),
         f"failed (failure): {RUN_URL}"),
        (_image_handler(poll=_poll_503),
         "GitHub run status for 'images.yml' could not be read (HTTP 503)"),
        (_image_handler(poll=_poll_in_progress),
         "Timed out after 5s waiting for images.yml run for aaaaaaa"),
        (_image_handler(poll=_poll_json_list),
         "GitHub run status for 'images.yml' returned an unexpected body (list)"),
        (_image_handler(poll=_poll_html),
         "GitHub run status for 'images.yml' was not JSON"),
    ],
    ids=["dispatch-refused", "dispatch-unreachable", "run-failed", "poll-503", "timeout",
         "poll-json-list", "poll-html"],
)
def test_infra_t3_host_prints_one_named_line_and_exits_one_when_the_workflow_breaks(
    monkeypatch, capsys, workflow_handler, expected
):
    code, sync = _run_main(monkeypatch, workflow_handler)

    assert code == 1
    sync.assert_not_called()
    err = capsys.readouterr().err
    lines = err.splitlines()
    assert len(lines) == 1 and lines[0].startswith("❌")
    assert expected in lines[0]
    assert "Traceback" not in err
    assert TOKEN not in err


@pytest.mark.parametrize("token_source", ["process-env", "dotenv"])
def test_the_dispatch_carries_the_selected_token_and_the_token_is_never_printed(monkeypatch, capsys, token_source):
    authorizations: list[str | None] = []

    def dispatch(request: httpx.Request) -> httpx.Response:
        authorizations.append(request.headers.get("authorization"))
        return httpx.Response(204)

    code, _sync = _run_main(
        monkeypatch, _image_handler(dispatch=dispatch, poll=_poll_failed_run), token_source=token_source,
    )

    assert code == 1
    assert authorizations == [f"Bearer {TOKEN}"]
    err = capsys.readouterr().err
    assert RUN_URL in err
    assert TOKEN not in err
