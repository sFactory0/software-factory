"""Tests for create-app CLI, modal-sandbox alias, cloud wiring, and sandbox staging."""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from sandbox.app_scaffolder import CloudWiringOptions, ensure_github_repo_and_push, wire_cloud_resources
from sandbox.core import LaunchResponse
from scripts.create_app import create_parser, _resolve_options, main as create_app_main
from shared.image import stage_app_template_into_image
from startup_support import inlined_startup


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


class TestCreateAppCliAndCloud(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.temp_dir.name)
        self.factory_root = _repo_root()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_create_app_help_and_modal_sandbox_alias(self):
        res_app = subprocess.run(
            [sys.executable, str(self.factory_root / "sandboxes" / "scripts" / "create_app.py"), "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_app.returncode, 0)
        self.assertIn("--provision-db", res_app.stdout)
        self.assertIn("--cloud", res_app.stdout)

        res_alias = subprocess.run(
            [sys.executable, str(self.factory_root / "sandboxes" / "sandbox" / "main.py"), "create-app", "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_alias.returncode, 0)
        self.assertIn("--provision-db", res_alias.stdout)
        self.assertIn("--deploy", res_alias.stdout)
        self.assertNotIn("--push-vault", res_app.stdout)

    def test_removed_push_vault_flag_is_rejected(self):
        for flag in ("--push-vault", "--db-name", "--bucket-name"):
            with self.subTest(flag=flag), self.assertRaises(SystemExit):
                create_parser().parse_args(["my-app", flag, "old-value"])

    def test_deploy_flag_wires_hosted_app_deploy(self):
        parser = create_parser()
        raw = ["my-live-app", "--deploy", "--subdomain", "preview", "--base-domain", "apps.example.com", "--skip-migrate"]
        args = parser.parse_args(raw)
        with patch("sys.stdin.isatty", return_value=False):
            _, cloud = _resolve_options(args, raw)
        self.assertTrue(cloud.deploy)
        self.assertEqual(cloud.subdomain, "preview")
        self.assertEqual(cloud.base_domain, "apps.example.com")
        self.assertTrue(cloud.skip_migrate)

        project_dir = self.tmp_path / "my-live-app"
        project_dir.mkdir()
        (project_dir / ".env").write_text("NODE_ENV=development\n", encoding="utf-8")
        mock_deploy = MagicMock(return_value=MagicMock(url="https://preview.apps.example.com", remote_dir="/root/my-live-app"))
        with patch.dict("os.environ", {"GH_ORG_NAME": "sFactory0"}, clear=False):
            res = wire_cloud_resources(
                "my-live-app",
                project_dir,
                cloud,
                repo_root=self.tmp_path,
                deploy_fn=mock_deploy,
            )
        self.assertEqual(res.deploy_result.url, "https://preview.apps.example.com")
        mock_deploy.assert_called_once()

    def test_cloud_shorthand_resolves_db_github_and_launch_and_keeps_s3_opt_in(self):
        parser = create_parser()
        raw = ["my-cloud-app", "--cloud", "--mobile-app"]
        args = parser.parse_args(raw)
        with patch("sys.stdin.isatty", return_value=False):
            req, cloud = _resolve_options(args, raw)
        self.assertTrue(req.mobile_app)
        self.assertTrue(req.db)
        self.assertTrue(cloud.github)
        self.assertTrue(cloud.provision_db)
        self.assertFalse(cloud.provision_s3)
        self.assertTrue(cloud.launch)
        self.assertTrue(cloud.mobile_app)

        raw_no_db = ["my-cloud-app", "--cloud", "--no-db", "--provision-s3"]
        args_no_db = parser.parse_args(raw_no_db)
        with patch("sys.stdin.isatty", return_value=False):
            req2, cloud2 = _resolve_options(args_no_db, raw_no_db)
        self.assertFalse(req2.db)
        self.assertFalse(cloud2.provision_db)
        self.assertTrue(cloud2.provision_s3)

    def test_cloud_no_db_provisions_nothing(self):
        parser = create_parser()
        raw = ["my-cloud-app", "--cloud", "--no-db"]
        with patch("sys.stdin.isatty", return_value=False):
            req, cloud = _resolve_options(parser.parse_args(raw), raw)
        self.assertFalse(req.db)
        self.assertFalse(cloud.provision_db)
        self.assertFalse(cloud.provision_s3)

    def test_auth_defaults_with_the_database_and_requires_it(self):
        parser = create_parser()
        with patch("sys.stdin.isatty", return_value=False):
            raw = ["my-app", "-y"]
            req, _ = _resolve_options(parser.parse_args(raw), raw)
            self.assertTrue(req.db and req.auth)
            raw = ["my-app", "--no-db"]
            req, _ = _resolve_options(parser.parse_args(raw), raw)
            self.assertFalse(req.db or req.auth, "auth is on by default only together with the database")
            raw = ["my-app", "--auth", "--no-db"]
            with self.assertRaisesRegex(ValueError, "--auth requires --db"):
                _resolve_options(parser.parse_args(raw), raw)

    def test_create_app_reports_adopted_features_and_the_unreachable_github_message(self):
        import io
        from contextlib import redirect_stdout

        target = self.tmp_path / "offline-app"
        out = io.StringIO()
        failed = subprocess.CompletedProcess(["pnpm", "install"], 1)
        real_run = subprocess.run
        with patch("sandbox.app_scaffolder._install.shutil.which", return_value="/usr/bin/pnpm"), \
                patch("sandbox.app_scaffolder._install.github_reachable", return_value=False), \
                patch("subprocess.run", side_effect=lambda cmd, **kw: failed if cmd[0] == "pnpm" else real_run(cmd, **kw)), \
                redirect_stdout(out):
            status = create_app_main([str(target), "-y", "--no-git", "--no-skills"])
        self.assertEqual(status, 0)
        text = out.getvalue()
        self.assertIn("Adopted features: web 1.1.1, styling 1.0.0, auth 1.0.0, database 1.1.0", text)
        self.assertIn("github.com cannot be reached", text)
        self.assertIn("  pnpm install", text, "the next steps still tell the user to install")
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
            project_name="recorded-app", project_dir=target, mobile_app=False, db=True, auth=False, skills=False,
            installed_deps=True, git_initialized=True, git_committed=True, reused_existing_git=False,
            template_dir=self.factory_root / "app-template", template_release=release, template_release_error=None,
            git_commit="a" * 40, git_branch="main",
            features=(AdoptedFeature("web", "1.0.0"), AdoptedFeature("styling", "1.0.0"), AdoptedFeature("database", "1.0.0")),
        )
        seen = {}

        def wire(name, directory, options, **kwargs):
            seen.update(options.adopted_features)
            return CloudWiringResult(
                github_repo="org/recorded-app", project_registered=True, recorded_features=("web", "styling"),
                pending_features=("database",),
            )

        out = io.StringIO()
        with patch("scripts.create_app.scaffold_app", return_value=scaffolded), \
                patch("sandbox.app_scaffolder._verification.verify_app_template_project",
                      return_value=AppTemplateVerification(True, ("payload files match their package versions: passed",))), \
                patch("sandbox.app_scaffolder.wire_cloud_resources", side_effect=wire), \
                redirect_stdout(out):
            status = create_app_main([str(target), "--github", "--no-auth", "--no-skills", "--no-install"])
        self.assertEqual(status, 0)
        self.assertEqual(seen, {"web": "1.0.0", "styling": "1.0.0", "database": "1.0.0"})
        self.assertIn("Recorded in the Project Feature Manifest: web 1.0.0, styling 1.0.0\n", out.getvalue())
        self.assertIn("Features awaiting staging verification: database", out.getvalue())
        self.assertIn("modal-sandbox projects verify recorded-app database", out.getvalue())

    def test_launch_without_github_or_repo_name_rejected(self):
        with patch("sys.stdin.isatty", return_value=False):
            with self.assertRaises(SystemExit) as ctx:
                create_app_main([str(self.tmp_path / "x"), "--launch", "--no-install", "--no-git"])
            self.assertNotEqual(ctx.exception.code, 0)

    def test_ensure_github_repo_and_push_creates_repo_and_uses_clean_origin(self):
        calls = []

        def fake_api(method, path, token, payload):
            calls.append((method, path, payload))
            if method == "GET":
                return 404, {"message": "Not Found"}
            return 201, {"full_name": "sFactory0/demo-app", "clone_url": "https://github.com/sFactory0/demo-app.git"}

        pushed = []

        def fake_push(project_dir, remote_url, token):
            pushed.append((project_dir, remote_url, token))

        full_name = ensure_github_repo_and_push(
            self.tmp_path,
            "sFactory0",
            "demo-app",
            public=False,
            gh_token="ghp_secret_tok",
            api_fn=fake_api,
            push_fn=fake_push,
        )
        self.assertEqual(full_name, "sFactory0/demo-app")
        self.assertEqual(calls[1], ("POST", "/orgs/sFactory0/repos", {"name": "demo-app", "private": True, "auto_init": False}))
        self.assertEqual(pushed[0][1], "https://github.com/sFactory0/demo-app.git")

    def test_wire_cloud_resources_uses_provisioning_and_preserves_local_env(self):
        project_dir = self.tmp_path / "my-saas"
        project_dir.mkdir()
        (project_dir / ".env").write_text("NODE_ENV=development\n", encoding="utf-8")

        launch_resp = LaunchResponse(sandbox_id="sb-1", app_name="my-saas", sandbox_name="my-saas-1234", t3_pair_url="https://t3.example")
        mock_launch = MagicMock(return_value=(MagicMock(), launch_resp))
        mock_gh = MagicMock(return_value="sFactory0/my-saas")
        provision_report = MagicMock(resources=())
        provision = MagicMock(return_value=provision_report)
        inventory = MagicMock(
            registered=True, recorded_features=(), notice=None, receipt_id=None, skipped_reason=None,
        )

        with patch.dict("os.environ", {"GH_ORG_NAME": "sFactory0", "GH_TOKEN": "ghp_tok"}, clear=False), \
                patch("sandbox.app_scaffolder._cloud.record_scaffold_project", return_value=inventory):
            res = wire_cloud_resources(
                "my-saas",
                project_dir,
                CloudWiringOptions(
                    github=True,
                    provision_db=True,
                    provision_s3=True,
                    launch=True,
                    mobile_app=True,
                ),
                repo_root=self.tmp_path,
                github_fn=mock_gh,
                provision_project_fn=provision,
                launch_fn=mock_launch,
            )

        self.assertEqual(res.github_repo, "sFactory0/my-saas")
        self.assertIs(res.provision_report, provision_report)
        self.assertEqual(res.launch_response.sandbox_id, "sb-1")
        self.assertEqual((project_dir / ".env").read_text(encoding="utf-8"), "NODE_ENV=development\n")
        provision.assert_called_once_with("my-saas", ["database", "object-storage"], owner="sFactory0", token="ghp_tok")
        launch_req = mock_launch.call_args.args[0]
        self.assertEqual(launch_req.repo, "sFactory0/my-saas")
        self.assertNotIn("t3", launch_req.model_fields_set)
        self.assertTrue(launch_req.react_native)

    def test_cloud_without_database_does_not_call_provisioning(self):
        project_dir = self.tmp_path / "no-db"
        project_dir.mkdir()
        (project_dir / ".env").write_text("NODE_ENV=development\n", encoding="utf-8")
        inventory = MagicMock(registered=True, recorded_features=(), notice=None, receipt_id=None, skipped_reason=None)
        provision = MagicMock()
        with patch.dict("os.environ", {"GH_ORG_NAME": "sFactory0", "GH_TOKEN": "ghp_tok"}, clear=False), \
                patch("sandbox.app_scaffolder._cloud.record_scaffold_project", return_value=inventory):
            res = wire_cloud_resources(
                "no-db", project_dir, CloudWiringOptions(github=True), repo_root=self.tmp_path,
                github_fn=MagicMock(return_value="sFactory0/no-db"), provision_project_fn=provision,
            )
        self.assertIsNone(res.provision_report)
        provision.assert_not_called()
        self.assertEqual((project_dir / ".env").read_text(encoding="utf-8"), "NODE_ENV=development\n")

    def test_stage_app_template_into_image_stages_blueprint_and_filtered_skills(self):
        mock_img = MagicMock()
        mock_img.add_local_dir.return_value = mock_img
        mock_img.add_local_file.return_value = mock_img

        out = stage_app_template_into_image(
            mock_img,
            template_dir=self.factory_root / "app-template",
            factory_root=self.factory_root,
        )
        self.assertIs(out, mock_img)
        remote_targets = [call.args[1] for call in mock_img.add_local_dir.call_args_list]
        self.assertIn("/opt/app-template", remote_targets)
        self.assertIn("/opt/app-template/_skills_source/.agents/skills", remote_targets)
        self.assertIn("/opt/app-template/_skills_source/docs/agents", remote_targets)

        skills_call = next(
            c for c in mock_img.add_local_dir.call_args_list
            if c.args[1] == "/opt/app-template/_skills_source/.agents/skills"
        )
        ignore_fn = skills_call.kwargs["ignore"]
        self.assertFalse(ignore_fn(Path("tdd/SKILL.md")))
        self.assertTrue(ignore_fn(Path("modal/SKILL.md")))
        self.assertTrue(ignore_fn(Path("close-modal-sandboxes/SKILL.md")))

    def test_startup_sh_caches_resource_plane_ca_and_includes_create_app_precedence(self):
        startup_sh = inlined_startup()
        content = startup_sh.read_text(encoding="utf-8")
        self.assertIn("create-app", content)
        self.assertIn("/root/.config/resource-plane/ca.crt", content)
        self.assertIn("/api/ca.crt", content)

    def test_create_app_runs_from_isolated_bin_path_without_third_party_packages(self):
        # Simulates /usr/local/bin/create-app running inside a Modal sandbox via /opt/sandboxes
        import importlib

        image_mod = importlib.import_module("shared.image")
        deps_repr = []
        cur = image_mod.base_image
        stack = [cur]
        seen = set()
        while stack:
            node = stack.pop()
            if id(node) in seen:
                continue
            seen.add(id(node))
            deps_repr.append(repr(node))
            for entry in getattr(node, "_deps_", lambda: ())():
                stack.append(entry)
        self.assertTrue(
            any("/opt/sandboxes/sandbox" in r for r in deps_repr)
            and any("/opt/sandboxes/shared" in r for r in deps_repr)
            or hasattr(image_mod, "REMOTE_SANDBOX_RUNTIME_DIR"),
            "shared.image must stage sandboxes/sandbox and sandboxes/shared into /opt/sandboxes",
        )

        # Also verify create_app local scaffold succeeds when modal/pydantic are absent
        script_copy = self.tmp_path / "create-app"
        script_copy.write_text(
            (self.factory_root / "sandboxes" / "scripts" / "create_app.py").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        target_app = self.tmp_path / "isolated-app"
        probe_code = (
            "import builtins, runpy, sys\n"
            "real_import = builtins.__import__\n"
            "def blocked(name, *a, **kw):\n"
            "    if name.split('.')[0] in ('modal', 'pydantic', 'httpx'):\n"
            "        raise ImportError(name)\n"
            "    return real_import(name, *a, **kw)\n"
            "builtins.__import__ = blocked\n"
            f"sys.path.insert(0, {str(self.factory_root / 'sandboxes')!r})\n"
            f"sys.argv = [{str(script_copy)!r}, {str(target_app)!r}, '-y', '--no-install', '--no-git']\n"
            f"runpy.run_path({str(script_copy)!r}, run_name='__main__')\n"
        )
        res = subprocess.run(
            [sys.executable, "-c", probe_code],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, f"stderr:\n{res.stderr}\nstdout:\n{res.stdout}")
        self.assertTrue((target_app / "apps" / "web" / "package.json").is_file())
