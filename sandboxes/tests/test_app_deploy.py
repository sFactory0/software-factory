"""Unit tests for host-only Hosted App deployment (deploy-app) and Caddy app routing."""

from __future__ import annotations

from pathlib import Path
from contextlib import redirect_stderr
from io import StringIO
import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from sandbox.app_deploy import (
    build_remote_app_env,
    check_app_route_collision,
    render_app_route,
    resolve_app_domain,
    resolve_deploy_target,
    serialize_dotenv,
)
from sandbox.app_deploy._cli import main as deploy_app_main
from sandbox.app_deploy._image_cleanup import cleanup_hosted_images, image_cleanup_script
from sandbox.infra_deploy import VpsSshConfig
from sandbox.main import main as sandbox_main
import pytest

pytestmark = pytest.mark.slow_sandbox


class TestAppDeployConfigAndCaddy(unittest.TestCase):
    """Tests target resolution, domain rules, env synthesis, and per-app Caddy snippets."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.dummy_key = self.tmp_path / "vps_key"
        self.dummy_key.write_text("dummy", encoding="utf-8")
        self.dummy_key.chmod(0o600)
        self.vps_config = VpsSshConfig(host="1.2.3.4", key_path=self.dummy_key)

    def tearDown(self):
        self.tmp.cleanup()

    def test_resolve_deploy_target_github_only_and_factory_guard(self):
        app_dir = self.tmp_path / "my-saas"
        app_dir.mkdir()
        (app_dir / "package.json").write_text('{"name":"my-saas"}', encoding="utf-8")

        t_gh = resolve_deploy_target(None, "custom-org/billing-app", cwd=app_dir, default_org="sFactory0")
        self.assertEqual(t_gh.org_name, "custom-org")
        self.assertEqual(t_gh.bare_repo, "billing-app")

        with self.assertRaisesRegex(ValueError, "--repo"):
            resolve_deploy_target(str(app_dir), None, cwd=self.tmp_path)

        factory_root = Path(__file__).resolve().parents[2]
        with self.assertRaises(ValueError):
            resolve_deploy_target(None, None, cwd=factory_root)

    def test_resolve_app_domain_and_build_remote_app_env(self):
        sub, fqdn = resolve_app_domain("my-app", "apps.example.com")
        self.assertEqual((sub, fqdn), ("my-app", "my-app.apps.example.com"))

        sub2, fqdn2 = resolve_app_domain("my-app", "apps.example.com", subdomain="demo.apps.example.com")
        self.assertEqual((sub2, fqdn2), ("demo", "demo.apps.example.com"))

        for reserved in ("docs", "deploy", "resources"):
            with self.assertRaises(ValueError):
                resolve_app_domain(reserved, "apps.example.com")
            with self.assertRaises(ValueError):
                resolve_app_domain("my-app", "apps.example.com", subdomain=reserved)

        env_dict = build_remote_app_env(
            {
                "NODE_ENV": "development",
                "NEXT_PUBLIC_APP_URL": "http://localhost:3000",
                "DATABASE_URL": "postgresql://u:p@db-host.example.com:54320/app?sslmode=verify-full&sslrootcert=/home/dev/.config/resource-plane/ca.crt",
                "BETTER_AUTH_SECRET": "sec123",
            },
            fqdn="my-app.apps.example.com",
            container_name="my-app-web",
        )
        self.assertEqual(env_dict["NODE_ENV"], "production")
        self.assertEqual(env_dict["NEXT_PUBLIC_APP_URL"], "https://my-app.apps.example.com")
        self.assertEqual(env_dict["EXPO_PUBLIC_API_URL"], "https://my-app.apps.example.com")
        self.assertEqual(env_dict["APP_CONTAINER_NAME"], "my-app-web")
        self.assertEqual(env_dict["RESOURCE_PLANE_CA_CERT"], "/app/.certs/ca.crt")
        self.assertIn("sslrootcert=%2Fapp%2F.certs%2Fca.crt", env_dict["DATABASE_URL"])
        self.assertIn('APP_CONTAINER_NAME=my-app-web', serialize_dotenv(env_dict))

    @patch("sandbox.app_deploy._caddy._ssh_run")
    def test_check_app_route_collision_detects_other_app_and_allows_redeploy(self, mock_ssh):
        mock_ssh.return_value = subprocess.CompletedProcess(
            [],
            0,
            "FILE:other-app.caddy\n" + render_app_route("other-app", "api.apps.example.com", "other-app-web:3000") + "\n---END---\n",
            "",
        )
        ok_self, _ = check_app_route_collision(self.vps_config, "other-app", "api.apps.example.com")
        self.assertTrue(ok_self)

        ok_other, msg = check_app_route_collision(self.vps_config, "new-app", "api.apps.example.com")
        self.assertFalse(ok_other)
        self.assertIn("already assigned", msg)

    def test_image_cleanup_removes_only_unused_images_for_this_app_and_warns_on_failure(self):
        fake_bin = self.tmp_path / "bin"
        fake_bin.mkdir()
        removed = self.tmp_path / "removed"
        fake_docker = fake_bin / "docker"
        fake_docker.write_text(
            "#!/usr/bin/env python3\n"
            "import os, sys\n"
            "args=sys.argv[1:]\n"
            "if args[:2] == ['inspect', '--format']:\n"
            " print('sha256:current' if args[-1] == 'my-app-web' else 'sha256:used'); sys.exit(0)\n"
            "if args[:2] == ['ps', '-aq']:\n print('running-other'); sys.exit(0)\n"
            "if args[:3] == ['image', 'ls', '--no-trunc']:\n"
            " print('ghcr.io/acme/my-app:old sha256:old')\n"
            " print('ghcr.io/acme/my-app:current sha256:current')\n"
            " print('ghcr.io/acme/my-app:previous sha256:previous')\n"
            " print('ghcr.io/acme/my-app:used sha256:used')\n"
            " print('ghcr.io/acme/other-app:old sha256:other')\n"
            " print('my-app-web:local sha256:local')\n"
            " print('ghcr.io/acme/my-app:cannot-remove sha256:bad'); sys.exit(0)\n"
            "if args[:2] == ['image', 'rm']:\n"
            " open(os.environ['REMOVED_IMAGES'], 'a').write(args[2]+'\\n')\n"
            " sys.exit(1 if args[2].endswith(':cannot-remove') else 0)\n"
            "sys.exit(2)\n",
            encoding="utf-8",
        )
        fake_docker.chmod(0o755)
        script = image_cleanup_script(
            "ghcr.io/acme/my-app", "my-app-web:local", "my-app-web", "sha256:previous"
        )
        env = {**os.environ, "PATH": f"{fake_bin}:{os.environ['PATH']}", "REMOVED_IMAGES": str(removed)}
        result = subprocess.run(["sh", "-c", script], env=env, capture_output=True, text=True, check=False)

        self.assertEqual(result.returncode, 0)
        removed_refs = set(removed.read_text(encoding="utf-8").splitlines())
        self.assertEqual(
            removed_refs,
            {"ghcr.io/acme/my-app:old", "ghcr.io/acme/my-app:cannot-remove", "my-app-web:local"},
        )
        self.assertIn("Warning: could not remove unused Hosted App image ghcr.io/acme/my-app:cannot-remove", result.stderr)

    @patch("sandbox.app_deploy._image_cleanup._ssh_run")
    def test_cleanup_ssh_failure_warns_and_does_not_raise(self, mock_ssh):
        mock_ssh.return_value = subprocess.CompletedProcess([], 1, "", "remote unavailable")
        with redirect_stderr(StringIO()) as stderr:
            cleanup_hosted_images(self.vps_config, "ghcr.io/acme/my-app", "my-app-web:local", "my-app-web", "")
        self.assertIn("Warning: Hosted App image cleanup failed: remote unavailable", stderr.getvalue())


class TestAppDeployCli(unittest.TestCase):
    """Tests CLI validation and modal-sandbox dispatch."""


    def test_cli_purge_requires_down_and_modal_sandbox_dispatch(self):
        with self.assertRaises(SystemExit) as ctx:
            deploy_app_main(["--purge"])
        self.assertNotEqual(ctx.exception.code, 0)

        with patch("scripts.deploy_app.main", return_value=0) as mock_main:
            with patch("sys.argv", ["modal-sandbox", "deploy-app", "--help"]):
                with self.assertRaises(SystemExit) as exc:
                    sandbox_main()
                self.assertEqual(exc.exception.code, 0)
                mock_main.assert_called_once_with(["--help"])

    def test_cli_refuses_directory_argument_and_names_repo_option(self):
        with tempfile.TemporaryDirectory() as directory:
            app_dir = Path(directory) / "my-app"
            app_dir.mkdir()
            with patch("sandbox.app_deploy._cli.deploy_app") as deploy:
                stderr = StringIO()
                with redirect_stderr(stderr), self.assertRaises(SystemExit) as refused:
                    deploy_app_main([str(app_dir)])
                self.assertEqual(refused.exception.code, 2)
                deploy.assert_not_called()
            self.assertIn("--repo", stderr.getvalue())

    def test_down_positional_app_name_remains_supported(self):
        with patch("sandbox.app_deploy._cli.teardown_app") as teardown:
            teardown.return_value = type("Result", (), {"message": "stopped"})()
            self.assertEqual(deploy_app_main(["down", "my-app", "--purge"]), 0)
            self.assertEqual(teardown.call_args.args[0].target, "my-app")


if __name__ == "__main__":
    unittest.main()
