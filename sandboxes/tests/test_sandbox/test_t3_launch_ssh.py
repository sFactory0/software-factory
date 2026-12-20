"""Launch, pairing, and SSH contracts for unconditional T3 Code."""

import io
import os
from pathlib import Path
import tempfile
from unittest.mock import MagicMock, patch

from shared.image import T3_STORAGE_MOUNT_PATH


def test_print_access_info_shows_pairing_url_and_persistent_storage():
    from sandbox.formatting import print_access_info

    output = io.StringIO()
    with patch("sys.stdout", output):
        print_access_info(
            app_name="app", sandbox_name="app-1", t3_url="https://t3.example", t3_port=3775,
            t3_pair_url="https://t3.example/pair#token=abc", t3_qr_code="█▀▀█",
            t3_persist=True, cloudflare_enabled=False,
        )
    assert "https://t3.example/pair#token=abc" in output.getvalue()
    assert "Factory Host persistent store" in output.getvalue()
    assert "█▀▀█" in output.getvalue()


def _launch(testing: bool = False, extra_dotenv: str = ""):
    from sandbox.main import create_parser, run_sandbox_launch
    from sandbox.t3_usage._tokens import mint_launch_usage_env

    sandbox = MagicMock()
    sandbox.object_id = "sb-unconditional-t3"
    sandbox.poll.return_value = None
    sandbox.exec.return_value.wait.return_value = 0
    tunnel = MagicMock(url="https://t3.example")
    sandbox.tunnels.return_value = {3775: tunnel}
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        (root / ".env").write_text(f"GH_TOKEN=dummy\nGH_ORG_NAME=example\n{extra_dotenv}")
        parser = create_parser()
        args = parser.parse_args(["-r", "repo", *( ["--testing"] if testing else [] )])
        extra_env = {}
        for line in extra_dotenv.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                extra_env[k.strip()] = v.strip()
        with (
            patch.dict(os.environ, {}, clear=False) as env,
            patch("modal.Sandbox.create", return_value=sandbox) as create,
            patch("modal.App.lookup"),
            patch("sandbox.main.build_sandbox_image") as build_image,
            patch("sandbox.main.load_ssh_pub_key", return_value="ssh-ed25519 dummy"),
            patch("sandbox.launcher._configure_t3"),
            patch("sandbox.writing_model.apply_on_launch"),
            patch("sandbox.launcher.resolve_factory_credentials", return_value=MagicMock(gh_token="dummy", gh_org_name="example", extra_env=extra_env)),
            patch("sandbox.launcher.mint_launch_usage_env", side_effect=mint_launch_usage_env),
        ):
            env.pop("GH_ORG", None)
            env.pop("GH_ORG_NAME", None)
            run_sandbox_launch(args, repo_root=root)
        return create.call_args.kwargs, build_image


def test_normal_launch_gets_fixed_t3_environment_image_tunnel_and_host_usage_creds():
    options, build_image = _launch(extra_dotenv="APPS_BASE_DOMAIN=factory.example\nT3_USAGE_SECRET=sec-123\n")
    env = options["env"]
    assert env["ENABLE_T3"] == env["ENABLE_BROWSER"] == "1"
    assert env["T3_PORT"] == "3775"
    assert env["T3_SSH_HOST"] == env["SANDBOX_NAME"]
    assert env["FLAGS_enforce_kernel_ipv6_support"] == "false"
    assert env["ENABLE_T3_PERSISTENCE"] == "1"
    assert "T3_USAGE_VOLUME" not in env
    assert T3_STORAGE_MOUNT_PATH not in options["volumes"]
    assert options["encrypted_ports"] == [3775]
    # Usage uploads use the host API origin, which serves /api/* to the Factory Backend (ADR 0200).
    assert env["T3_USAGE_URL"] == "https://api.factory.example/api/t3-usage"
    assert env["T3_USAGE_TOKEN"]
    assert env["T3_USAGE_WRITER_ID"].startswith(env["SANDBOX_NAME"])
    assert env["GH_REPO"] == "example/repo"
    assert "GH_ORG" not in env
    assert "GH_ORG_NAME" not in env
    build_image.assert_called_once_with(modal_tooling=False, react_native=False, xfce=False)


def test_testing_launch_syncs_usage_with_host_creds_and_mounts_no_history():
    options, _ = _launch(testing=True, extra_dotenv="APPS_BASE_DOMAIN=factory.example\nT3_USAGE_SECRET=sec-123\n")
    env = options["env"]
    assert env["ENABLE_T3"] == "1"
    assert env["ENABLE_T3_PERSISTENCE"] == "1"
    assert T3_STORAGE_MOUNT_PATH not in options["volumes"]
    # Usage uploads use the host API origin, which serves /api/* to the Factory Backend (ADR 0200).
    assert env["T3_USAGE_URL"] == "https://api.factory.example/api/t3-usage"
    assert env["T3_USAGE_TOKEN"]
    assert env["T3_USAGE_WRITER_ID"].startswith(env["SANDBOX_NAME"])
    assert env["GH_REPO"] == "example/test-repo"
    assert "GH_ORG" not in env
    assert "GH_ORG_NAME" not in env
