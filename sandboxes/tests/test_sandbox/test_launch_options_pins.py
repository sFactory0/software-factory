"""Characterization pins for the launch options (ADR 0150): what the launcher computes for each combination.

These tests pin today's behavior before the options become one registry. They run the real
launcher against fakes: no Modal object is created.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import uuid
from unittest.mock import MagicMock, patch

import pytest

from sandbox._launcher_secrets import LaunchSecrets
from sandbox.cli import create_parser
from sandbox.core import LaunchRequest
from sandbox.launcher import SandboxLauncher
from shared.image._dockerfile import resolve_owner
from shared.image._playwright import playwright_reference

pytestmark = pytest.mark.slow_sandbox


FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "launch_options"
MANIFEST = Path(__file__).resolve().parents[2] / "shared" / "image" / "manifest.yaml"
# Derived from their sources rather than copied into the matrix, so one fact has one authority (ADR 0148, decision 2).
DERIVED_ENV_KEYS = ("WORKSTATION_MANIFEST_DIGEST", "WORKSTATION_PLAYWRIGHT_IMAGE")
BASE_ENV_KEYS = frozenset({
    "SSH_AUTHORIZED_KEY", "PORT", "HOSTNAME", "APP_NAME", "MODAL_APP_NAME", "SANDBOX_NAME",
    "TZ", "DEFAULT_TIMEZONE", "OPENCODE_ENV_PATH", "FACTORY_PROVIDER_PLAN_B64",
})

CASES: dict[str, dict] = {
    "none": {},
    "testing": {"testing": True},
    "vm": {"vm": True},
    "vm_memory": {"vm": True, "memory": 4},
    "xfce": {"xfce": True},
    "xfce_custom": {"xfce": True, "xfce_port": 6080, "xfce_password": "pw"},
    "xfce_web_port_password": {"xfce": True, "xfce_password": "pw"},
    "react_native": {"react_native": True},
    "react_native_port": {"react_native": True, "metro_port": 9000},
    "admin": {"admin": True},
    "modal": {"modal": True},
    "sops": {"sops": True},
    "modal_sops": {"modal": True, "sops": True},
    "no_cloudflare": {"no_cloudflare": True},
    "profile": {"profile": "work"},
    "snapshot": {"from_snapshot": "im-123"},
    "repo_full_clone": {"name": None, "repo": "owner/repo", "full_clone": True},
    "everything": {
        "react_native": True, "xfce": True, "xfce_port": 6080, "modal": True,
        "sops": True, "vm": True, "memory": 2, "no_cloudflare": True,
    },
}


def run_case(kwargs: dict, *, launch_secrets: LaunchSecrets | None = None) -> dict:
    """Launches one request against fakes and returns what the launcher computed."""
    kwargs = {"name": "box", **kwargs}
    sandbox = MagicMock()
    sandbox.object_id = "sb-pin"
    sandbox.poll.return_value = None
    sandbox.tunnels.return_value = {}
    sandbox.exec.return_value.wait.return_value = 0
    build_image = MagicMock(return_value=MagicMock())
    with (
        patch.dict(os.environ, {"GH_TOKEN": "t", "GH_ORG_NAME": "owner"}, clear=True),
        patch("modal.Sandbox.create", return_value=sandbox) as create,
        patch("modal.App.lookup"),
        patch("sandbox.launcher.uuid.uuid4", return_value=uuid.UUID(int=0)),
        patch("modal.Image.from_id"),
        patch("modal.Volume.from_name", side_effect=lambda name, **_: f"volume:{name}"),
        patch("sandbox.profiles.get_client_for_profile"),
        patch("sandbox.profiles.parse_modal_tokens_env", return_value={"p": "t"}),
        patch("sandbox._launcher_secrets.build_sandbox_secrets",
              return_value=launch_secrets or LaunchSecrets(env={}, secrets=[])),
        patch(
            "sandbox.snapshots.get_snapshot",
            side_effect=lambda image_id, **_: {
                "image_id": image_id,
                "launch_config": {
                    "vm": False, "memory": None, "modal": False, "sops": False,
                    "react_native": False, "metro_port": 8081, "no_cloudflare": False,
                    "xfce": False, "xfce_port": 3000, "xfce_password": None,
                    "testing": False, "repo": None, "github_branch": None,
                },
            },
        ),
    ):
        running = SandboxLauncher.run(
            req=LaunchRequest(**kwargs),
            repo_root=Path("/nonexistent-pin-root"),
            build_image_fn=build_image,
            load_pubkey_fn=lambda: "ssh-ed25519 pin",
            resolve_git_identity_fn=lambda: {},
            resolve_provenance_fn=lambda root: {},
            resolve_vault_bundle_fn=lambda *a, **k: None,
        )
    options = create.call_args.kwargs
    response = running.response.model_dump()
    for volatile in ("sandbox_id", "app_name", "sandbox_name", "ssh_config", "t3_qr_code", "t3_url", "xfce_url"):
        response.pop(volatile)
    return {
        "env": {k: v for k, v in options["env"].items() if k not in BASE_ENV_KEYS},
        "encrypted_ports": options["encrypted_ports"],
        "unencrypted_ports": options["unencrypted_ports"],
        "volumes": {path: str(volume) for path, volume in sorted(options["volumes"].items())},
        "runtime": options["runtime"],
        "image_args": {k: v for k, v in build_image.call_args.kwargs.items()} if build_image.called else None,
        "response": response,
    }


def manifest_digest_of_source() -> str:
    """The digest the launcher declares, computed from the manifest file's bytes when called.

    It does not call manifest_digest(): a test that repeats the production calculation cannot catch a defect in it.
    """
    return hashlib.sha256(MANIFEST.read_bytes()).hexdigest()[:16]


@pytest.mark.parametrize("case", sorted(CASES))
def test_launcher_computes_the_pinned_environment_ports_and_volumes(case):
    expected = json.loads((FIXTURES / "launcher_matrix.json").read_text())[case]
    computed = json.loads(json.dumps(run_case(CASES[case])))
    computed["env"] = {k: v for k, v in computed["env"].items() if k not in DERIVED_ENV_KEYS}
    assert computed == expected


@pytest.mark.parametrize("case", sorted(CASES))
def test_launcher_declares_the_manifest_digest_and_playwright_image_of_their_sources(case):
    env = run_case(CASES[case])["env"]
    if "from_snapshot" in CASES[case]:
        # A snapshot's image manifest is unknown, so the launcher declares neither value (_compiler.py).
        assert not set(DERIVED_ENV_KEYS) & set(env)
        return
    assert env["WORKSTATION_MANIFEST_DIGEST"] == manifest_digest_of_source()
    # An explicit owner keeps a developer's DOCKERHUB_OWNER out of the expectation.
    assert env["WORKSTATION_PLAYWRIGHT_IMAGE"] == playwright_reference(resolve_owner({}))


def test_the_pinned_matrix_covers_exactly_the_cases_listed_here():
    assert set(json.loads((FIXTURES / "launcher_matrix.json").read_text())) == set(CASES)


def test_a_delivered_factory_host_connection_is_declared_as_workstation_access():
    delivered = LaunchSecrets(
        env={"FACTORY_HOST_SSH_HOST": "factory.example.com", "FACTORY_HOST_SSH_PRIVATE_KEY": "key"},
        secrets=[],
    )
    computed = run_case({"admin": True}, launch_secrets=delivered)
    assert computed["env"]["WORKSTATION_ACCESS_FACTORY_HOST"] == "available"


def test_vm_memory_sizes_swapfile_to_twice_the_value_or_two_gb_by_default():
    assert run_case({"vm": True})["env"]["SWAP_GB"] == "2"
    assert run_case({"vm": True, "memory": 4})["env"]["SWAP_GB"] == "8"


# --- command line: parse result and --help text -------------------------------------------------

LAUNCH_ARGV = [
    ["--name", "box"],
    ["--name", "box", "--vm", "--memory", "3", "--no-cloudflare", "--sops", "--modal", "--profile", "p"],
    ["--name", "box", "--testing"],
    ["--name", "box", "--react-native", "--metro-port", "9000"],
    ["--name", "box", "--xfce", "--xfce-port", "6080", "--xfce-password", "pw", "--no-ssh-config"],
    ["-r", "o/r", "-b", "dev", "--full-clone", "--test", "--remote", "--endpoint-url", "https://x"],
    ["--name", "box", "--from-snapshot", "im-1"],
    ["--snapshot", "sb-1", "--terminate", "--snapshot-ttl", "7", "--snapshot-timeout", "9"],
]


@pytest.mark.parametrize("argv", LAUNCH_ARGV, ids=[" ".join(a) for a in LAUNCH_ARGV])
def test_parser_result_for_launch_arguments_is_pinned(argv):
    table = json.loads((FIXTURES / "cli_parse.json").read_text())
    assert vars(create_parser().parse_args(argv)) == table[" ".join(argv)]


def test_the_pinned_parse_table_covers_exactly_the_arguments_listed_here():
    assert set(json.loads((FIXTURES / "cli_parse.json").read_text())) == {" ".join(a) for a in LAUNCH_ARGV}


def test_help_text_is_pinned(monkeypatch):
    monkeypatch.setenv("COLUMNS", "100")
    parser = create_parser()
    parser.prog = "modal-sandbox"  # argv[0] differs by how pytest is invoked
    help_text = parser.format_help()
    assert help_text == (FIXTURES / "launch_help.txt").read_text()
    assert "Delegate execution to the Factory Backend." in help_text


# --- request and command line checks: which option counts as "set" and which error comes first ---

def _request_error(**kwargs) -> str | None:
    from sandbox.core import validate_launch_request

    try:
        validate_launch_request(LaunchRequest(name="n", **kwargs))
    except ValueError as exc:
        return str(exc)
    return None


def _command_line_error(argv: list[str], capsys) -> str | None:
    from sandbox.cli import validate_args

    parser = create_parser()
    try:
        validate_args(parser, parser.parse_args(["--name", "n", *argv]))
    except SystemExit:
        return capsys.readouterr().err.strip().splitlines()[-1].split("error: ", 1)[1]
    return None


MEMORY = "--memory must be positive GB and can only be used with --vm."

REQUEST_ERRORS = [
    ({"memory": 0, "vm": True}, MEMORY),
    ({"memory": 0}, MEMORY),
    ({"memory": 2}, MEMORY),
    ({"memory": 2, "vm": True}, None),
    ({"memory": 2, "xfce": True}, None),
    ({"memory": 2, "metro_port": 3775}, MEMORY),
]


@pytest.mark.parametrize(("kwargs", "expected"), REQUEST_ERRORS, ids=[str(k) for k, _ in REQUEST_ERRORS])
def test_launch_request_checks_report_the_pinned_first_error(kwargs, expected):
    assert _request_error(**kwargs) == expected


COMMAND_LINE_ERRORS = [
    (["--memory", "2"], None),  # the launch request check owns this message
]


@pytest.mark.parametrize(("argv", "expected"), COMMAND_LINE_ERRORS, ids=[" ".join(a) for a, _ in COMMAND_LINE_ERRORS])
def test_command_line_checks_report_the_pinned_first_error(argv, expected, capsys):
    assert _command_line_error(argv, capsys) == expected


@pytest.mark.parametrize("flag", ["--t3", "--t3code", "--t3-port", "--t3-ssh-host", "--t3-usage-volume", "--no-t3-persist", "--browser"])
def test_removed_launch_options_are_unknown(flag):
    with pytest.raises(SystemExit):
        create_parser().parse_args(["--name", "n", flag])


def test_testing_launch_syncs_t3_usage_like_a_normal_launch():
    normal = run_case({})
    testing = run_case({"testing": True})
    assert "/root/.t3-storage" not in normal["volumes"]
    assert "/root/.t3-storage" not in testing["volumes"]
    assert "T3_USAGE_VOLUME" not in normal["env"]
    assert normal["env"]["ENABLE_T3_PERSISTENCE"] == "1"
    assert testing["env"]["ENABLE_T3_PERSISTENCE"] == "1"
    assert testing["env"]["ANTIGRAVITY_DATA_DIR"] == normal["env"]["ANTIGRAVITY_DATA_DIR"]
