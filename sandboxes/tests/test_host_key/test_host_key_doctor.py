"""`modal-sandbox doctor credentials`: names and states only, never a value, even partly."""

import json
from pathlib import Path

import httpx
import pytest

from host_key_support import FakeStore, HOST, known_hosts_line, unreachable_store
from sandbox import host_ssh
from sandbox.credentials_map import credential_names
from sandbox.host_key import PinStatus, _doctor, _store

pytestmark = pytest.mark.slow_sandbox

# Distinct, recognisable sentinels: if any piece of one reaches the output, a test fails.
TOKEN = "tok-SENTINEL-9f3a7c1d"
GH_TOKEN = "ghp_SENTINEL_4b8e2d6a"
SSH_KEY = (
    "-----BEGIN OPENSSH PRIVATE KEY-----SENTINEL-c1e5-----END OPENSSH PRIVATE KEY-----"
)
SENTINELS = (TOKEN, GH_TOKEN, "SENTINEL", "9f3a7c1d", "4b8e2d6a", "c1e5")
ENV_NAMES = (
    *host_ssh.ALL_NAMES,
    "RESOURCE_PLANE_DOMAIN",
    "RESOURCE_PLANE_URL",
    "DB_HOST_URL",
    "APPS_BASE_DOMAIN",
    "RESOURCE_PLANE_ADMIN_TOKEN",
    "RESOURCE_PLANE_TOKEN",
    "DB_HOST_TOKEN",
    "GH_TOKEN",
    "GITHUB_TOKEN",
    "GH_ORG_NAME",
    "GH_ORG",
    "FACTORY_BACKEND_LOCAL",
)
PINNED = known_hosts_line(HOST, "ssh-ed25519", 1) + "\n"


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv(host_ssh.HOST, HOST)
    monkeypatch.setenv(host_ssh.PRIVATE_KEY, SSH_KEY)
    monkeypatch.setenv("RESOURCE_PLANE_DOMAIN", "plane.example.test")
    monkeypatch.setenv("RESOURCE_PLANE_ADMIN_TOKEN", TOKEN)
    monkeypatch.setenv("GH_TOKEN", GH_TOKEN)
    monkeypatch.setenv("GH_ORG_NAME", "my-org")


def plane(status=200, *, boom=None, body=None, seen=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if boom:
            raise boom
        return httpx.Response(
            status,
            json=body
            if body is not None
            else {"result": {"content": [{"text": "[]"}]}},
        )

    return httpx.Client(transport=httpx.MockTransport(handler))


def run(capsys, *, client=None, status="local", dotenv=None):
    from sandbox.host_key import PinStatus

    code = _doctor.main(
        ["credentials"],
        dotenv=dotenv if dotenv is not None else {},
        client=client,
        status_fn=lambda host, port: PinStatus(
            status, "the store said no" if status == "unreachable" else ""
        ),
    )
    out, err = capsys.readouterr()
    return code, out + err


def assert_no_secret(text):
    for sentinel in SENTINELS:
        assert sentinel not in text


def test_everything_usable_prints_states_only_and_exits_zero(configured, capsys):
    seen = []
    code, text = run(capsys, client=plane(seen=seen))
    assert code == 0
    for line in (
        "FACTORY_HOST_SSH_HOST",
        "RESOURCE_PLANE_ADMIN_TOKEN",
        "GH_TOKEN",
        "GH_ORG_NAME",
        "RESOURCE_PLANE_DOMAIN",
    ):
        assert line in text
    assert "set, accepted" in text and "pinned" in text and "All good." in text
    assert "need attention" not in text
    assert_no_secret(text)
    assert (
        len(seen) == 1
        and json.loads(seen[0].content)["params"]["name"] == "list_projects"
    )  # one read-only call


def test_a_rejected_token_is_named_and_explained_without_its_value(configured, capsys):
    code, text = run(capsys, client=plane(401))
    assert code == 1
    assert (
        "set, rejected" in text
        and "RESOURCE_PLANE_ADMIN_TOKEN" in text
        and "stale or wrong" in text
    )
    assert_no_secret(text)


def test_a_dashboard_launch_copy_is_not_described_as_a_manual_environment_value(
    configured, monkeypatch, capsys
):
    monkeypatch.setenv(
        "FACTORY_CREDENTIAL_SOURCES",
        json.dumps({"RESOURCE_PLANE_ADMIN_TOKEN": "dashboard"}),
    )
    code, text = run(capsys, client=plane(401))
    assert code == 1
    assert "delivered by the Factory Dashboard from the saved Resource Plane connection" in text
    assert "relaunch this sandbox" in text
    assert_no_secret(text)


def test_an_unreachable_resource_plane_is_reported_as_unreachable(configured, capsys):
    code, text = run(
        capsys, client=plane(boom=httpx.ConnectError(f"cannot connect with {TOKEN}"))
    )
    assert code == 1 and "set, unreachable" in text
    assert_no_secret(text)


def test_a_server_error_is_unreachable_not_rejected(configured, capsys):
    _, text = run(capsys, client=plane(503))
    assert "set, unreachable" in text and "503" in text and "rejected" not in text


def test_a_tool_error_after_authentication_still_means_accepted(configured, capsys):
    _, text = run(capsys, client=plane(body={"error": {"message": "boom"}}))
    assert "set, accepted" in text


def test_a_fallback_token_name_is_reported_by_name_only(
    configured, monkeypatch, capsys
):
    monkeypatch.delenv("RESOURCE_PLANE_ADMIN_TOKEN")
    monkeypatch.setenv("RESOURCE_PLANE_TOKEN", TOKEN)
    code, text = run(capsys, client=plane())
    assert code == 0 and "RESOURCE_PLANE_TOKEN" in text and "fallback" in text
    assert_no_secret(text)


def test_a_legacy_factory_host_ssh_name_is_reported_as_a_fallback(
    configured, monkeypatch, capsys
):
    monkeypatch.delenv(host_ssh.HOST)
    monkeypatch.setenv("RESOURCE_PLANE_SSH_HOST", HOST)
    code, text = run(capsys, client=plane())
    assert code == 0 and "RESOURCE_PLANE_SSH_HOST" in text and "fallback" in text
    assert_no_secret(text)


def test_values_from_the_factory_root_dotenv_count_and_are_used(capsys):
    dotenv = {
        "FACTORY_HOST_SSH_HOST": HOST,
        "FACTORY_HOST_SSH_KEY": "/nowhere",
        "RESOURCE_PLANE_DOMAIN": "plane.example.test",
        "RESOURCE_PLANE_ADMIN_TOKEN": TOKEN,
        "GH_TOKEN": GH_TOKEN,
        "GH_ORG_NAME": "my-org",
    }
    seen = []
    code, text = run(capsys, client=plane(seen=seen), dotenv=dotenv)
    assert code == 0 and ".env" in text
    assert seen[0].headers["authorization"] == f"Bearer {TOKEN}"  # the call used it ...
    assert_no_secret(text)  # ... and the output never shows it


def test_nothing_set_says_unset_for_each_and_does_not_call_the_resource_plane(capsys):
    seen = []
    code, text = run(capsys, client=plane(seen=seen), status="unpinned")
    assert code == 1 and seen == []
    assert (
        text.count("unset") >= 5 and "unknown" in text
    )  # no host: the host key cannot be checked
    assert "need attention" in text
    assert (
        "saved Connection" in text and "Factory Host" in text
    )  # a saved Connection may hold what is unset here


@pytest.mark.parametrize(
    "status, expected",
    [
        ("local", "pinned  (from the local known_hosts file)"),
        ("store", "pinned  (from the Factory Config Store"),
        ("unpinned", "unpinned  (run: modal-sandbox host pin)"),
        ("unreachable", "unknown  (the store said no)"),
    ],
)
def test_the_host_key_line_says_where_the_pin_came_from(
    configured, capsys, status, expected
):
    code, text = run(capsys, client=plane(), status=status)
    assert expected in text
    assert code == (0 if status in ("local", "store") else 1)


def test_the_real_pin_check_reads_the_store_without_writing_the_local_file(
    configured, monkeypatch, capsys
):
    from sandbox.host_key._known_hosts import known_hosts_path

    store = FakeStore(PINNED)
    monkeypatch.setattr(_store, "open_store", lambda: store)
    code = _doctor.main(["credentials"], dotenv={}, client=plane())
    text = capsys.readouterr().out
    assert code == 0 and "from the Factory Config Store" in text
    assert store.writes == [] and not known_hosts_path().exists()
    monkeypatch.setattr(_store, "open_store", unreachable_store)
    _doctor.main(["credentials"], dotenv={}, client=plane())
    assert "unknown" in capsys.readouterr().out


def test_the_environment_is_restored_after_dotenv_values_were_made_visible(
    monkeypatch, capsys
):
    import os

    run(
        capsys,
        client=plane(),
        dotenv={
            "RESOURCE_PLANE_ADMIN_TOKEN": TOKEN,
            "RESOURCE_PLANE_DOMAIN": "plane.example.test",
        },
    )
    assert (
        "RESOURCE_PLANE_ADMIN_TOKEN" not in os.environ
        and "RESOURCE_PLANE_DOMAIN" not in os.environ
    )


USABLE = {
    host_ssh.HOST: HOST,
    host_ssh.PRIVATE_KEY: SSH_KEY,
    "RESOURCE_PLANE_DOMAIN": "plane.example.test",
    "RESOURCE_PLANE_ADMIN_TOKEN": TOKEN,
    "GH_TOKEN": GH_TOKEN,
    "GH_ORG_NAME": "my-org",
}
DOTENV_ONLY = {
    host_ssh.HOST: HOST,
    "RESOURCE_PLANE_DOMAIN": "plane.example.test",
    "RESOURCE_PLANE_ADMIN_TOKEN": TOKEN,
    "GH_ORG_NAME": "my-org",
}
# label -> (process environment, factory-root .env, client factory, (pin state, pin detail)).
# The expected text lives in doctor_credentials_golden.json, captured before the report was refactored (ADR 0227).
GOLDEN_SCENARIOS = {
    "usable": (USABLE, {}, lambda: plane(), ("local", "")),
    "nothing": ({}, {}, lambda: None, ("unpinned", "")),
    "rejected": (USABLE, {}, lambda: plane(401), ("local", "")),
    "unreachable_plane": (USABLE, {}, lambda: plane(boom=httpx.ConnectError("x")), ("store", "")),
    "http_503": (USABLE, {}, lambda: plane(503), ("local", "")),
    "store_unreachable": (USABLE, {}, lambda: plane(), ("unreachable", "the store said no")),
    "fallback_token": (
        {**USABLE, "RESOURCE_PLANE_ADMIN_TOKEN": "", "RESOURCE_PLANE_TOKEN": TOKEN},
        {},
        lambda: plane(),
        ("local", ""),
    ),
    "dashboard_copy": (
        {**USABLE, "FACTORY_CREDENTIAL_SOURCES": json.dumps({"RESOURCE_PLANE_ADMIN_TOKEN": "dashboard"})},
        {},
        lambda: plane(401),
        ("local", ""),
    ),
    "dotenv_only": ({}, DOTENV_ONLY, lambda: plane(), ("local", "")),
}
GOLDEN = json.loads((Path(__file__).with_name("doctor_credentials_golden.json")).read_text())


@pytest.mark.parametrize("label", sorted(GOLDEN_SCENARIOS))
def test_the_cli_text_and_exit_code_are_pinned_for_each_scenario(label, monkeypatch, capsys):
    environment, dotenv, client, (pin, detail) = GOLDEN_SCENARIOS[label]
    for name in (*credential_names(), *host_ssh.ALL_NAMES, "FACTORY_CREDENTIAL_SOURCES"):
        monkeypatch.delenv(name, raising=False)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    code = _doctor.main(
        ["credentials"],
        dotenv=dotenv,
        client=client(),
        status_fn=lambda host, port: PinStatus(pin, detail),
    )
    assert code == GOLDEN[label]["code"]
    assert capsys.readouterr().out == GOLDEN[label]["text"]


def test_a_saved_connection_reads_as_set_in_the_report_the_backend_renders(configured, capsys):
    """Presence asks the saved Host Configuration first (ADR 0227, decision 4); the probe is not involved."""

    def saved_for(names):
        return "exa_api_key" if "EXA_API_KEY" in names else None

    code = _doctor.main(
        ["credentials"],
        dotenv={},
        client=plane(),
        status_fn=lambda host, port: PinStatus("local"),
        saved_for=saved_for,
    )
    out = capsys.readouterr().out
    line = next(line for line in out.splitlines() if line.lstrip().startswith("EXA_API_KEY"))
    assert line.endswith("set  (saved in Factory Settings > Connections)")
    assert code == 0  # the configured environment is usable, so the report still ends "All good."
    assert "All good." in out
    assert_no_secret(out)
