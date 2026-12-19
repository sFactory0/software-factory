"""Tests for the create-app CLI, modal-sandbox alias, and cloud wiring."""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import pytest

from sandbox.app_scaffolder import CloudWiringOptions, wire_cloud_resources
from sandbox.app_scaffolder._github import ensure_github_repo_and_push_details
from scripts.create_app import create_parser, _resolve_options, main as create_app_main

pytestmark = pytest.mark.slow_sandbox


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


class TestCreateAppCliAndCloud(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.temp_dir.name)
        self.factory_root = _repo_root()

    def tearDown(self):
        self.temp_dir.cleanup()

    @pytest.fixture(autouse=True)
    def _app_template(self, app_template):
        self.app_template = app_template

    def test_create_app_help_and_modal_sandbox_alias(self):
        res_app = subprocess.run(
            [
                sys.executable,
                str(self.factory_root / "sandboxes" / "scripts" / "create_app.py"),
                "--help",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_app.returncode, 0)
        self.assertIn("--provision-db", res_app.stdout)
        for removed in ("--cloud", "--launch", "--vm", "--profile", "--push-vault"):
            self.assertNotIn(removed, res_app.stdout)

        res_alias = subprocess.run(
            [
                sys.executable,
                str(self.factory_root / "sandboxes" / "sandbox" / "main.py"),
                "create-app",
                "--help",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_alias.returncode, 0)
        self.assertIn("--provision-db", res_alias.stdout)
        self.assertIn("--deploy", res_alias.stdout)

    def test_deploy_flag_without_github_fails_before_deploy_work(self):
        parser = create_parser()
        raw = [
            "my-live-app",
            "--deploy",
            "--subdomain",
            "preview",
            "--base-domain",
            "apps.example.com",
            "--skip-migrate",
        ]
        args = parser.parse_args(raw)
        # Option resolution refuses --deploy without --github (the repository must be pushed before deployment).
        with patch("sys.stdin.isatty", return_value=False):
            with self.assertRaisesRegex(ValueError, "requires --github"):
                _resolve_options(args, raw)

        # Wiring refuses the same combination, and the deploy step never runs.
        cloud = CloudWiringOptions(
            deploy=True,
            github=False,
            subdomain="preview",
            base_domain="apps.example.com",
            skip_migrate=True,
        )
        project_dir = self.tmp_path / "my-live-app"
        project_dir.mkdir()
        (project_dir / ".env").write_text("NODE_ENV=development\n", encoding="utf-8")
        mock_deploy = MagicMock(
            return_value=MagicMock(
                url="https://preview.apps.example.com", remote_dir="/root/my-live-app"
            )
        )
        with patch.dict("os.environ", {"GH_ORG_NAME": "sFactory0"}, clear=False):
            with self.assertRaisesRegex(ValueError, "requires --github"):
                wire_cloud_resources(
                    "my-live-app",
                    project_dir,
                    cloud,
                    repo_root=self.tmp_path,
                    deploy_fn=mock_deploy,
                )
        mock_deploy.assert_not_called()

    def test_deploy_flag_with_github_uses_repository_target(self):
        options = CloudWiringOptions(deploy=True, github=True)
        project_dir = self.tmp_path / "my-app"
        project_dir.mkdir()
        deploy = MagicMock(
            return_value=MagicMock(url="https://my-app.apps.example.com")
        )
        with (
            patch.dict(
                "os.environ",
                {"GH_ORG_NAME": "sFactory0", "GH_TOKEN": "test-token"},
                clear=False,
            ),
            patch(
                "sandbox.app_scaffolder._cloud.ensure_github_repo_and_push_details"
            ) as push,
        ):
            push.return_value = MagicMock(
                full_name="sFactory0/my-app",
                created=False,
                branch="main",
                default_branch="main",
                project_commit="a" * 40,
                default_branch_commit="a" * 40,
            )
            result = wire_cloud_resources(
                "my-app",
                project_dir,
                options,
                repo_root=self.tmp_path,
                deploy_fn=deploy,
            )
        self.assertEqual(result.deploy_result.url, "https://my-app.apps.example.com")
        request = deploy.call_args.args[0]
        self.assertIsNone(request.target)
        self.assertEqual(request.repo, "sFactory0/my-app")

    def test_cloud_flags_are_explicit_and_independent(self):
        parser = create_parser()
        credentials = MagicMock(gh_token="synthetic-token", gh_org_name="synthetic-org")
        raw = ["my-cloud-app", "--github", "--provision-db", "--mobile-app"]
        with (
            patch("sys.stdin.isatty", return_value=False),
            patch("sandbox.config.resolve_factory_credentials", return_value=credentials),
            patch("sandbox.env_store.resolve_gh_token", return_value="synthetic-token"),
            patch("scripts.create_app._has_git_authorship", return_value=True),
            patch.dict(
                "os.environ",
                {"GH_TOKEN": "synthetic-token", "GITHUB_TOKEN": "", "GH_ORG_NAME": "synthetic-org", "GH_ORG": ""},
                clear=False,
            ),
        ):
            req, cloud = _resolve_options(parser.parse_args(raw), raw)
            self.assertTrue(req.mobile_app)
            self.assertTrue(req.db)
            self.assertTrue(cloud.github)
            self.assertTrue(cloud.provision_db)
            self.assertFalse(cloud.provision_s3)
            self.assertFalse(hasattr(cloud, "launch"))

            raw_no_db = ["my-cloud-app", "--github", "--no-db", "--provision-s3"]
            req2, cloud2 = _resolve_options(parser.parse_args(raw_no_db), raw_no_db)
            self.assertFalse(req2.db)
            self.assertFalse(cloud2.provision_db)
            self.assertTrue(cloud2.provision_s3)

    def test_provision_flags_require_github(self):
        parser = create_parser()
        raw = ["my-app", "--provision-db"]
        with patch("sys.stdin.isatty", return_value=False):
            with self.assertRaisesRegex(ValueError, "require --github"):
                _resolve_options(parser.parse_args(raw), raw)

    def test_auth_defaults_with_the_database_and_requires_it(self):
        parser = create_parser()
        with patch("sys.stdin.isatty", return_value=False):
            raw = ["my-app", "-y"]
            req, _ = _resolve_options(parser.parse_args(raw), raw)
            self.assertTrue(req.db and req.auth)
            raw = ["my-app", "--no-db"]
            req, _ = _resolve_options(parser.parse_args(raw), raw)
            self.assertFalse(
                req.db or req.auth,
                "auth is on by default only together with the database",
            )
            raw = ["my-app", "--auth", "--no-db"]
            with self.assertRaisesRegex(ValueError, "--auth requires --db"):
                _resolve_options(parser.parse_args(raw), raw)

    def test_create_app_reports_adopted_features_and_the_unreachable_github_message(
        self,
    ):
        import io
        from contextlib import redirect_stdout

        target = self.tmp_path / "offline-app"
        out = io.StringIO()
        failed = subprocess.CompletedProcess(["pnpm", "install"], 1)
        real_run = subprocess.run
        with (
            patch(
                "sandbox.app_scaffolder._install.shutil.which",
                return_value="/usr/bin/pnpm",
            ),
            patch(
                "sandbox.app_scaffolder._install.github_reachable", return_value=False
            ),
            patch(
                "subprocess.run",
                side_effect=lambda cmd, **kw: (
                    failed if cmd[0] == "pnpm" else real_run(cmd, **kw)
                ),
            ),
            patch.dict("os.environ", {"APP_TEMPLATE_DIR": str(self.app_template)}),
            redirect_stdout(out),
        ):
            status = create_app_main([str(target), "-y", "--no-git", "--no-skills"])
        self.assertEqual(status, 0)
        text = out.getvalue()
        self.assertIn(
            "Adopted features: web 1.3.0, styling 1.0.0, auth 1.1.0, database 1.2.0",
            text,
        )
        self.assertIn("github.com cannot be reached", text)
        self.assertIn(
            "  pnpm install", text, "the next steps still tell the user to install"
        )
        self.assertTrue((target / "Dockerfile").is_file())

    def test_github_flow_passes_the_adopted_features_and_prints_what_was_recorded(self):
        import io
        from contextlib import redirect_stdout

        from sandbox.app_scaffolder import AppScaffoldResult, CloudWiringResult
        from sandbox.app_scaffolder._features import AdoptedFeature
        from sandbox.app_scaffolder._release import TemplateRelease
        from sandbox.app_scaffolder._verification import AppTemplateVerification

        target = self.tmp_path / "recorded-app"
        release = TemplateRelease("2.0.0", "app-template/v2.0.0", "c" * 40, "d" * 64)
        scaffolded = AppScaffoldResult(
            project_name="recorded-app",
            project_dir=target,
            mobile_app=False,
            db=True,
            auth=False,
            skills=False,
            installed_deps=True,
            git_initialized=True,
            git_committed=True,
            reused_existing_git=False,
            template_dir=self.factory_root / "app-template",
            template_release=release,
            template_release_error=None,
            git_commit="a" * 40,
            git_branch="main",
            features=(
                AdoptedFeature("web", "1.0.0"),
                AdoptedFeature("styling", "1.0.0"),
                AdoptedFeature("database", "1.0.0"),
            ),
        )
        seen = {}

        def wire(name, directory, options, **kwargs):
            seen.update(
                {
                    item.feature_id: item.version
                    for item in kwargs["scaffold_result"].features
                }
            )
            self.assertTrue(kwargs["verification"].passed)
            return CloudWiringResult(
                github_repo="org/recorded-app",
                project_registered=True,
                recorded_features=("web", "styling"),
                pending_features=("database",),
            )

        out = io.StringIO()
        credentials = MagicMock(gh_token="synthetic-token", gh_org_name="synthetic-org")
        with (
            patch("scripts.create_app.scaffold_app", return_value=scaffolded),
            patch("sandbox.config.resolve_factory_credentials", return_value=credentials),
            patch("sandbox.env_store.resolve_gh_token", return_value="synthetic-token"),
            patch("scripts.create_app._has_git_authorship", return_value=True),
            patch.dict(
                "os.environ",
                {"GH_TOKEN": "synthetic-token", "GITHUB_TOKEN": "", "GH_ORG_NAME": "synthetic-org", "GH_ORG": ""},
                clear=False,
            ),
            patch(
                "sandbox.app_scaffolder._verification.verify_app_template_project",
                return_value=AppTemplateVerification(
                    True, ("payload files match their package versions: passed",)
                ),
            ),
            patch("sandbox.app_scaffolder.wire_cloud_resources", side_effect=wire),
            redirect_stdout(out),
        ):
            status = create_app_main(
                [str(target), "--github", "--no-auth", "--no-skills", "--no-install"]
            )
        self.assertEqual(status, 0)
        self.assertEqual(
            seen, {"web": "1.0.0", "styling": "1.0.0", "database": "1.0.0"}
        )
        self.assertIn(
            "Recorded in the Project Feature Manifest: web 1.0.0, styling 1.0.0\n",
            out.getvalue(),
        )
        self.assertIn(
            "Features awaiting staging verification: database", out.getvalue()
        )
        self.assertIn(
            "modal-sandbox projects verify recorded-app database", out.getvalue()
        )

    def test_ensure_github_repo_and_push_creates_repo_and_uses_clean_origin(self):
        calls = []

        def fake_api(method, path, token, payload):
            calls.append((method, path, payload))
            if method == "GET":
                return 404, {"message": "Not Found"}
            return 201, {
                "full_name": "sFactory0/demo-app",
                "clone_url": "https://github.com/sFactory0/demo-app.git",
            }

        pushed = []

        def fake_push(project_dir, remote_url, token):
            pushed.append((project_dir, remote_url, token))

        pushed_result = ensure_github_repo_and_push_details(
            self.tmp_path,
            "sFactory0",
            "demo-app",
            public=False,
            gh_token="ghp_secret_tok",
            api_fn=fake_api,
            push_fn=fake_push,
        )
        self.assertEqual(pushed_result.full_name, "sFactory0/demo-app")
        self.assertEqual(
            calls[1],
            (
                "POST",
                "/orgs/sFactory0/repos",
                {"name": "demo-app", "private": True, "auto_init": False},
            ),
        )
        self.assertEqual(pushed[0][1], "https://github.com/sFactory0/demo-app.git")

    def test_wire_cloud_resources_uses_provisioning_and_preserves_local_env(self):
        project_dir = self.tmp_path / "my-saas"
        project_dir.mkdir()
        (project_dir / ".env").write_text("NODE_ENV=development\n", encoding="utf-8")

        mock_gh = MagicMock(return_value="sFactory0/my-saas")
        provision_report = MagicMock(resources=())
        provision = MagicMock(return_value=provision_report)
        inventory = MagicMock(
            registered=True,
            recorded_features=(),
            notice=None,
            receipt_id=None,
            skipped_reason=None,
        )

        with (
            patch.dict(
                "os.environ",
                {"GH_ORG_NAME": "sFactory0", "GH_TOKEN": "ghp_tok"},
                clear=False,
            ),
            patch(
                "sandbox.app_scaffolder._cloud.record_scaffold_project",
                return_value=inventory,
            ),
        ):
            res = wire_cloud_resources(
                "my-saas",
                project_dir,
                CloudWiringOptions(
                    github=True,
                    provision_db=True,
                    provision_s3=True,
                ),
                repo_root=self.tmp_path,
                github_fn=mock_gh,
                provision_project_fn=provision,
            )

        self.assertEqual(res.github_repo, "sFactory0/my-saas")
        self.assertIs(res.provision_report, provision_report)
        self.assertEqual(
            (project_dir / ".env").read_text(encoding="utf-8"), "NODE_ENV=development\n"
        )
        provision.assert_called_once_with(
            "my-saas",
            ["database", "object-storage"],
            owner="sFactory0",
            token="ghp_tok",
        )

    def test_cloud_without_database_does_not_call_provisioning(self):
        project_dir = self.tmp_path / "no-db"
        project_dir.mkdir()
        (project_dir / ".env").write_text("NODE_ENV=development\n", encoding="utf-8")
        inventory = MagicMock(
            registered=True,
            recorded_features=(),
            notice=None,
            receipt_id=None,
            skipped_reason=None,
        )
        provision = MagicMock()
        with (
            patch.dict(
                "os.environ",
                {"GH_ORG_NAME": "sFactory0", "GH_TOKEN": "ghp_tok"},
                clear=False,
            ),
            patch(
                "sandbox.app_scaffolder._cloud.record_scaffold_project",
                return_value=inventory,
            ),
        ):
            res = wire_cloud_resources(
                "no-db",
                project_dir,
                CloudWiringOptions(github=True),
                repo_root=self.tmp_path,
                github_fn=MagicMock(return_value="sFactory0/no-db"),
                provision_project_fn=provision,
            )
        self.assertIsNone(res.provision_report)
        provision.assert_not_called()
        self.assertEqual(
            (project_dir / ".env").read_text(encoding="utf-8"), "NODE_ENV=development\n"
        )


def test_github_api_request_uses_the_shared_seam_and_keeps_error_bodies(monkeypatch):
    from github_transport_support import ScriptedTransport, json_response
    from sandbox.app_scaffolder import _github
    from sandbox.github import GitHubClient

    transport = ScriptedTransport(json_response({"message": "Not Found"}, status=404))
    monkeypatch.setattr(
        _github,
        "GitHubClient",
        lambda *args, **kwargs: GitHubClient(*args, transport=transport, **kwargs),
    )
    status, body = _github.github_api_request("GET", "/repos/owner/app", "secret-token")
    assert (status, body) == (404, {"message": "Not Found"})
    request = transport.requests[0]
    assert request.headers["Authorization"] == "Bearer secret-token"
    assert request.headers["User-Agent"] == "software-factory-create-app"


def test_github_api_request_transport_failure_names_only_the_cause(monkeypatch):
    from github_transport_support import ScriptedTransport
    from sandbox.app_scaffolder import _github
    from sandbox.github import GitHubClient

    transport = ScriptedTransport(TimeoutError("while sending secret-token"))
    monkeypatch.setattr(
        _github,
        "GitHubClient",
        lambda *args, **kwargs: GitHubClient(*args, transport=transport, **kwargs),
    )
    with pytest.raises(
        RuntimeError, match="GitHub request failed: TimeoutError"
    ) as failure:
        _github.github_api_request("GET", "/repos/owner/app", "secret-token")
    assert "secret-token" not in str(failure.value)
