"""Tests for App Template materialization, overlays, mobile identifiers, and workspace safety."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import pytest

from sandbox.app_scaffolder import (
    AppScaffoldRequest,
    sanitize_identifiers,
    scaffold_app,
)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


class TestAppScaffolderTemplate(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.temp_dir.name)
        self.factory_root = _repo_root()

    @pytest.fixture(autouse=True)
    def _app_template(self, app_template):
        self.template_dir = app_template

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_sanitize_identifiers(self):
        self.assertEqual(
            sanitize_identifiers("My Cool App!"),
            ("my-cool-app", "mycoolapp", "com.app.mycoolapp"),
        )
        self.assertEqual(sanitize_identifiers("123app"), ("123app", "app123app", "com.app.app123app"))

    def test_minimal_web_only_scaffold(self):
        target = self.tmp_path / "minimal-web"
        res = scaffold_app(
            AppScaffoldRequest(
                project_name="minimal-web",
                project_dir=target,
                mobile_app=False,
                db=False,
                auth=False,
                skills=False,
                install=False,
                git=False,
                template_dir=self.template_dir,
            )
        )

        self.assertEqual(res.project_name, "minimal-web")
        root_pkg = json.loads((target / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(root_pkg["name"], "minimal-web")
        self.assertNotIn("mobile", root_pkg["scripts"])
        self.assertNotIn("skills:update", root_pkg["scripts"])

        self.assertTrue((target / "apps" / "web" / "lib" / "env.ts").is_file())
        self.assertTrue((target / "apps" / "web" / "next.config.ts").is_file())
        web_tsconfig = json.loads((target / "apps" / "web" / "tsconfig.json").read_text(encoding="utf-8"))
        self.assertIn(".next/dev/types/**/*.ts", web_tsconfig["include"])
        gitignore = (target / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("next-env.d.ts", gitignore)
        self.assertIn("*.tsbuildinfo", gitignore)
        next_cfg = (target / "apps" / "web" / "next.config.ts").read_text(encoding="utf-8")
        self.assertIn("loadWorkspaceEnv()", next_cfg)
        self.assertIn('output: "standalone"', next_cfg)
        # The web feature's payload files are written from the package, not kept as a second copy in the starter.
        self.assertTrue((target / "Dockerfile").is_file())
        self.assertTrue((target / ".dockerignore").is_file())
        self.assertTrue((target / "docker-compose.yml").is_file())
        self.assertFalse((target / "docker-compose.db.yml").exists())
        compose_text = (target / "docker-compose.yml").read_text(encoding="utf-8")
        # The scaffolded compose file is the portable one; the Factory Host's network, mount and CA path are the Host Overlay's (ADR 0144).
        for host_only in (
            "dbhost-network",
            ".certs",
            "RESOURCE_PLANE_CA_CERT",
            "container_name",
        ):
            self.assertNotIn(host_only, compose_text.split("services:", 1)[1])
        dockerfile_text = (target / "Dockerfile").read_text(encoding="utf-8")
        self.assertLess(
            dockerfile_text.index("pnpm install"),
            dockerfile_text.index("NODE_ENV=production"),
        )
        self.assertFalse((target / "apps" / "mobile").exists())
        self.assertFalse((target / "apps" / "web" / "db").exists())
        self.assertFalse((target / "apps" / "web" / "lib" / "auth.ts").exists())
        self.assertFalse((target / ".agents").exists())

        web_pkg = json.loads((target / "apps" / "web" / "package.json").read_text(encoding="utf-8"))
        self.assertNotIn("drizzle-orm", web_pkg["dependencies"])
        self.assertNotIn("better-auth", web_pkg["dependencies"])
        self.assertEqual(
            sorted(a for a in web_pkg["dependencies"] if a.startswith("@repo/")),
            ["@repo/styling", "@repo/web"],
        )
        self.assertEqual([item.feature_id for item in res.features], ["web", "styling"])
        self.assertNotIn("DATABASE_URL", (target / ".env").read_text(encoding="utf-8"))

    def test_full_stack_scaffold_with_mobile_db_auth_and_random_secret(self):
        target = self.tmp_path / "Full-Stack-App"
        res = scaffold_app(
            AppScaffoldRequest(
                project_name="Full-Stack-App",
                project_dir=target,
                mobile_app=True,
                db=True,
                auth=True,
                skills=True,
                install=False,
                git=False,
                template_dir=self.template_dir,
                skills_source_dir=self.factory_root,
            )
        )

        root_pkg = json.loads((target / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(root_pkg["name"], "Full-Stack-App")
        self.assertIn("mobile", root_pkg["scripts"])
        self.assertIn("skills:update", root_pkg["scripts"])

        web_pkg = json.loads((target / "apps" / "web" / "package.json").read_text(encoding="utf-8"))
        self.assertIn("drizzle-orm", web_pkg["dependencies"])
        self.assertNotIn("pg", web_pkg["dependencies"], "the database package owns its driver")
        self.assertIn("better-auth", web_pkg["dependencies"])
        self.assertEqual(web_pkg["scripts"]["db:migrate"], "node scripts/migrate.mjs")
        self.assertEqual(
            [item.feature_id for item in res.features],
            ["web", "styling", "auth", "database", "mobile", "agent-skills"],
        )

        # Local Environment database of the database feature's compose file; local sign-up is open by default.
        self.assertIn(
            "resolveDatabaseConfig",
            (target / "apps" / "web" / "drizzle.config.ts").read_text(encoding="utf-8"),
        )
        self.assertIn(
            "createDb(schema)",
            (target / "apps" / "web" / "db" / "index.ts").read_text(encoding="utf-8"),
        )
        self.assertTrue((target / "docker-compose.db.yml").is_file())

        # Random auth secret generated rather than static placeholder
        env_text = (target / ".env").read_text(encoding="utf-8")
        self.assertIn("DATABASE_URL=postgres://postgres:postgres@localhost:5432/app\n", env_text)
        # The guidance for running the portable compose file with the local database: the service name replaces localhost.
        for text in (env_text, (target / ".env.example").read_text(encoding="utf-8")):
            self.assertIn("postgres://postgres:postgres@database:5432/app", text)
            self.assertIn(
                "docker compose -f docker-compose.yml -f docker-compose.db.yml up -d --build --wait",
                text,
            )
            self.assertIn("http://127.0.0.1:3000", text)
            self.assertIn("WEB_PORT=<port>", text)
        self.assertIn("BETTER_AUTH_SECRET=", env_text)
        self.assertIn("\nSIGNUP_OPEN=true\n", env_text)
        self.assertIn("\nSIGNUP_ALLOWLIST=\n", env_text)
        for env_file in (
            env_text,
            (target / ".env.example").read_text(encoding="utf-8"),
        ):
            self.assertIn("\nSIGNUP_OPEN=true\n", env_file)
            self.assertIn("\nSIGNUP_ALLOWLIST=\n", env_file)
        self.assertNotIn("development-insecure-secret-key-32chars!!", env_text)
        self.assertNotIn("replace-with-32-char-random-secret", env_text)
        self.assertEqual((target / ".env").stat().st_mode & 0o777, 0o600)

        # Parameterized mobile identifiers
        app_json = json.loads((target / "apps" / "mobile" / "app.json").read_text(encoding="utf-8"))
        self.assertEqual(app_json["expo"]["name"], "Full-Stack-App")
        self.assertEqual(app_json["expo"]["slug"], "full-stack-app")
        self.assertEqual(app_json["expo"]["scheme"], "fullstackapp")
        self.assertEqual(app_json["expo"]["ios"]["bundleIdentifier"], "com.app.fullstackapp")
        self.assertEqual(app_json["expo"]["android"]["package"], "com.app.fullstackapp")

        mobile_pkg = json.loads((target / "apps" / "mobile" / "package.json").read_text(encoding="utf-8"))
        self.assertIn("expo-secure-store", mobile_pkg["dependencies"])
        self.assertTrue(mobile_pkg["dependencies"]["@repo/styling"].endswith("/styling-1.0.0.tgz"))
        self.assertTrue(mobile_pkg["dependencies"]["@repo/web"].endswith("/web-1.3.0.tgz"))
        self.assertNotIn("@repo/theme", mobile_pkg["dependencies"])
        self.assertNotIn("@repo/types", mobile_pkg["dependencies"])

        if shutil.which("node"):
            serve_apk = target / "apps" / "mobile" / "scripts" / "serve-apk.js"
            proc = subprocess.run(
                [
                    "node",
                    "-e",
                    f"const m = require({json.dumps(str(serve_apk))}); console.log(JSON.stringify(m.loadMobileAppMeta({json.dumps(str(target / 'apps' / 'mobile'))})));",
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            meta = json.loads(proc.stdout.strip())
            self.assertEqual(meta["name"], "Full-Stack-App")
            self.assertEqual(meta["slug"], "full-stack-app")
            self.assertEqual(meta["basePackageId"], "com.app.fullstackapp")

    def test_existing_standalone_sandbox_workspace_merges_gitignore_and_preserves_git(
        self,
    ):
        target = self.tmp_path / "sandbox-app"
        target.mkdir()
        subprocess.run(["git", "init", "-b", "main", str(target)], capture_output=True, check=True)
        (target / ".gitignore").write_text(".env\n.venv/\nmy-custom-ignore/\n", encoding="utf-8")
        git_env = {
            **os.environ,
            "GIT_AUTHOR_NAME": "Tester",
            "GIT_AUTHOR_EMAIL": "tester@example.com",
            "GIT_COMMITTER_NAME": "Tester",
            "GIT_COMMITTER_EMAIL": "tester@example.com",
        }
        subprocess.run(["git", "-C", str(target), "add", ".gitignore"], check=True, env=git_env)
        subprocess.run(
            ["git", "-C", str(target), "commit", "-m", "initial commit"],
            check=True,
            env=git_env,
        )

        with unittest.mock.patch.dict(os.environ, git_env):
            res = scaffold_app(
                AppScaffoldRequest(
                    project_name="sandbox-app",
                    project_dir=target,
                    mobile_app=False,
                    db=False,
                    auth=False,
                    skills=False,
                    install=False,
                    git=True,
                    force=False,
                    template_dir=self.template_dir,
                )
            )

        self.assertTrue(res.reused_existing_git)
        self.assertTrue(res.git_committed)
        gitignore = (target / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("my-custom-ignore/", gitignore)
        self.assertIn("node_modules/", gitignore)
        log = subprocess.run(
            ["git", "-C", str(target), "log", "--oneline"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(len(log.stdout.strip().splitlines()), 2)

    def test_non_empty_directory_refused_without_force_and_allowed_with_force(self):
        target = self.tmp_path / "existing"
        target.mkdir()
        (target / "README.md").write_text("existing content", encoding="utf-8")

        with self.assertRaises(ValueError) as ctx:
            scaffold_app(
                AppScaffoldRequest(
                    project_name="existing",
                    project_dir=target,
                    skills=False,
                    install=False,
                    git=False,
                    force=False,
                    template_dir=self.template_dir,
                )
            )
        self.assertIn("--force", str(ctx.exception))

        res = scaffold_app(
            AppScaffoldRequest(
                project_name="existing",
                project_dir=target,
                skills=False,
                install=False,
                git=False,
                force=True,
                template_dir=self.template_dir,
            )
        )
        self.assertTrue((res.project_dir / "apps" / "web" / "package.json").is_file())
