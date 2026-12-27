"""Tests for cached GitHub repo picker, Builder sandbox repo launch, idle threads, and web_app toggle."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from github_transport_support import ScriptedTransport, json_response

from sandbox.apps import (
    CachedGitHubRepo,
    CreateAppPayload,
    FactoryStateStore,
    LaunchCoordinator,
    RepositoryCatalogCache,
    build_initial_thread_prompt,
    derive_app_slug,
    derive_app_title,
    fetch_github_org_repos,
    normalize_repo_spec,
    set_coordinator_factory,
    set_launch_dispatcher,
)
from sandbox.apps._prompts import GENERIC_REPO_OPEN_PROMPT
from sandbox.core import LaunchResponse
from sandbox.env_store import VaultBundle
from sandbox.web import app as web_router_app

pytestmark = pytest.mark.slow_sandbox


class _RepoFakeSandbox:
    """Fake Modal sandbox supporting git clone, vault unpack, dep install, T3 WS idle thread, and start."""

    def __init__(self, sandbox_id: str = "sb-repo-1", *, fail_idle_ws: bool = False):
        self.object_id = sandbox_id
        self.running = True
        self.fail_idle_ws = fail_idle_ws
        self.calls: list[tuple[tuple[str, ...], str | None]] = []
        self._thread_seq = 0

    def poll(self):
        return None if self.running else 137

    def exec(self, *cmd: str, **_kwargs):
        cmd_str = " ".join(cmd)
        proc = MagicMock()
        stdin_chunks: list[str] = []
        proc.stdin = MagicMock()
        proc.stdin.write.side_effect = lambda data: stdin_chunks.append(
            data.decode("utf-8") if isinstance(data, bytes) else str(data)
        )

        stdout_val = ""
        stderr_val = ""
        rc = 0

        if "server-runtime.json" in cmd_str and "environment-id" in cmd_str:
            stdout_val = json.dumps(
                {
                    "environment_id": "env-repo",
                    "settings": {
                        "providerInstances": {
                            "antigravity": {"driver": "antigravity", "enabled": True}
                        }
                    },
                    "caches": {
                        "antigravity": {
                            "auth": {"status": "authenticated"},
                            "models": [
                                {"slug": "gemini-helium", "isDefault": True}
                            ],
                        }
                    },
                }
            )
        elif cmd[:3] == ("t3", "project", "add"):
            app_dir = cmd[-1]
            stdout_val = f"Added project proj:{app_dir} (Repo) at {app_dir}.\n"
        elif cmd[:3] == ("t3", "thread", "list"):
            stdout_val = json.dumps({"threads": []})
        elif cmd[:2] == ("node", "-e"):
            if self.fail_idle_ws:
                rc = 1
                stderr_val = "ws rpc unavailable"
            else:
                self._thread_seq += 1
                branch = "sf/wt"
                if stdin_chunks:
                    try:
                        branch = (
                            json.loads("".join(stdin_chunks)).get("branch") or branch
                        )
                    except Exception:
                        pass
                stdout_val = json.dumps(
                    {
                        "threadId": f"idle-thread-{self._thread_seq}",
                        "projectId": "proj:ws",
                        "worktreePath": f"/root/.t3/worktrees/acme-api/wt-{self._thread_seq}",
                        "branch": branch,
                    }
                )
        elif cmd[:3] == ("t3", "thread", "show"):
            stdout_val = json.dumps(
                {
                    "threadId": cmd[3] if len(cmd) > 3 else "thread:fb",
                    "worktreePath": "/root/.t3/worktrees/cli-tool/wt-fb",
                    "branch": "sf/fb",
                }
            )
        elif cmd[:3] == ("t3", "thread", "send"):
            stdout_val = json.dumps({"delivered": True})
        elif cmd[:3] == ("t3", "thread", "start"):
            self._thread_seq += 1
            stdout_val = json.dumps(
                {"threadId": f"thread:{self._thread_seq}", "projectId": "proj:cli"}
            )
        elif cmd[:3] == ("t3", "auth", "pairing"):
            stdout_val = json.dumps({"credential": "tok-repo-pair"})

        def _wait():
            self.calls.append((cmd, "".join(stdin_chunks) or None))
            return rc

        proc.wait.side_effect = _wait
        proc.stdout.read.return_value = stdout_val
        proc.stderr.read.return_value = stderr_val
        return proc



class TestGitHubRepoPickerAndWebAppToggle(unittest.TestCase):
    def test_normalize_repo_spec_and_slug_derivation(self):
        self.assertEqual(
            normalize_repo_spec("acme-api", default_org="my-org"),
            ("my-org/acme-api", "my-org", "acme-api"),
        )
        self.assertEqual(
            normalize_repo_spec("https://github.com/other/cool.git"),
            ("other/cool", "other", "cool"),
        )
        with self.assertRaises(ValueError):
            normalize_repo_spec("acme-api", default_org=None)
        with self.assertRaises(ValueError):
            normalize_repo_spec("a/b/c")

        self.assertEqual(
            derive_app_slug("", repo="my-org/acme-api", existing_slugs={"acme-api"}),
            "acme-api-2",
        )
        self.assertEqual(derive_app_title("", repo="my-org/acme-api"), "acme-api")

    def test_normalize_repo_spec_names_the_connection_on_a_factory_host(self):
        with patch.dict(os.environ, {"FACTORY_BACKEND_LOCAL": "1"}):
            with self.assertRaises(ValueError) as caught:
                normalize_repo_spec("acme-api", default_org=None)
        message = str(caught.exception)
        self.assertIn("no GitHub organization is connected", message)
        self.assertIn("connect a GitHub Organization in Factory Settings → Connections", message)
        self.assertNotIn("GH_ORG_NAME", message)

    def test_payload_web_app_defaults_and_prompt_builder(self):
        scratch_next = CreateAppPayload(prompt="Build CRM")
        self.assertTrue(scratch_next.resolved_web_app())

        scratch_blank = CreateAppPayload(prompt="CLI tool", template="blank")
        self.assertFalse(scratch_blank.resolved_web_app())

        repo_empty = CreateAppPayload(repo="my-org/acme-api")
        self.assertEqual(repo_empty.prompt, "")
        self.assertFalse(repo_empty.resolved_web_app())

        raw = "Refactor auth middleware"
        self.assertEqual(
            build_initial_thread_prompt(
                raw,
                template="nextjs",
                app_dir="/root/app",
                dev_port=3001,
                web_app=False,
            ),
            raw,
        )
        repo_web = build_initial_thread_prompt(
            raw,
            template="nextjs",
            app_dir="/root/acme",
            dev_port=3002,
            web_app=True,
            repo="my-org/acme",
        )
        self.assertIn("PORT=3002", repo_web)
        self.assertIn("http://localhost:3002", repo_web)

        empty_repo_web = build_initial_thread_prompt(
            "",
            template="nextjs",
            app_dir="/root/acme",
            dev_port=3003,
            web_app=True,
            repo="my-org/acme",
        )
        self.assertIn("run-app", empty_repo_web)
        self.assertIn("3003", empty_repo_web)

    def test_fetch_github_org_repos_paginates_filters_archived_and_infra_repos(self):
        def handler(request):
            url = request.url
            if url.endswith("/users/my-org"):
                return json_response({"login": "my-org", "type": "Organization"})
            if "orgs/my-org/repos" in url and "page=2" not in url:
                return json_response(
                    [
                        {"name": "config", "full_name": "my-org/config", "owner": {"login": "my-org"}, "archived": False, "updated_at": "2026-11-26T10:00:00Z"},
                        {"name": "env-store", "full_name": "my-org/env-store", "owner": {"login": "my-org"}, "archived": False, "updated_at": "2026-11-26T10:00:00Z"},
                        {"name": "caddy-store", "full_name": "my-org/caddy-store", "owner": {"login": "my-org"}, "archived": False, "updated_at": "2026-11-26T10:00:00Z"},
                        {"name": "old-repo", "full_name": "my-org/old-repo", "owner": {"login": "my-org"}, "archived": True, "updated_at": "2026-11-26T10:00:00Z"},
                        {"name": "alpha", "full_name": "my-org/alpha", "owner": {"login": "my-org"}, "private": True, "default_branch": "main", "updated_at": "2026-11-25T10:00:00Z"},
                    ],
                    headers={"Link": '<https://api.github.com/orgs/my-org/repos?page=2>; rel="next"'},
                )
            if "page=2" in url:
                return json_response(
                    [
                        {"name": "beta", "full_name": "my-org/beta", "owner": {"login": "my-org"}, "private": False, "default_branch": "develop", "updated_at": "2026-11-26T12:00:00Z"},
                    ]
                )
            raise AssertionError(f"Unexpected URL: {url}")

        transport = ScriptedTransport(handler=handler)
        repos = fetch_github_org_repos("my-org", "ghp_secret", transport=transport)
        self.assertEqual([r.full_name for r in repos], ["my-org/beta", "my-org/alpha"])
        self.assertEqual(repos[0].default_branch, "develop")
        self.assertTrue(repos[1].private)
        self.assertEqual(transport.requests[0].headers["Authorization"], "Bearer ghp_secret")
        self.assertEqual(transport.requests[0].headers["User-Agent"], "software-factory-control-plane")

    def test_store_persists_repo_catalog_cache(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = FactoryStateStore(root_dir=Path(tmpdir))
            empty = store.get_repo_catalog()
            self.assertEqual(empty.repos, [])
            self.assertIsNone(empty.refreshed_at)

            catalog = RepositoryCatalogCache(
                org="my-org",
                refreshed_at="2026-11-26T12:00:00+00:00",
                repos=[
                    CachedGitHubRepo(full_name="my-org/api", name="api", owner="my-org")
                ],
            )
            store.save_repo_catalog(catalog)
            loaded = FactoryStateStore(root_dir=Path(tmpdir)).get_repo_catalog()
            self.assertEqual(loaded.org, "my-org")
            self.assertEqual(len(loaded.repos), 1)
            self.assertEqual(loaded.repos[0].full_name, "my-org/api")

    def test_open_repo_without_prompt_clones_injects_vault_and_creates_idle_thread(
        self,
    ):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = FactoryStateStore(root_dir=Path(tmpdir))
            sb = _RepoFakeSandbox("sb-builder-repo")
            mock_launch = MagicMock(
                return_value=(
                    sb,
                    LaunchResponse(
                        sandbox_id="sb-builder-repo",
                        app_name="builder-sandbox",
                        sandbox_name="builder-repo-1",
                        t3_url="https://ta-repo-3775.w.modal.host",
                    ),
                )
            )
            mock_bundle = MagicMock(
                return_value=VaultBundle(
                    dotenv_b64=base64.b64encode(b"SECRET_KEY=xyz\n").decode("ascii"),
                    git_author_name="Repo Bot",
                    git_author_email="bot@example.com",
                )
            )
            coord = LaunchCoordinator(
                store=store,
                launch_fn=mock_launch,
                sandbox_from_id_fn=lambda _sid, **_kw: sb,
                resolve_bundle_fn=mock_bundle,
                env={"GH_ORG_NAME": "my-org", "GH_TOKEN": "ghp_tok123"},
            )

            app1, req1 = coord.create_and_dispatch(
                CreateAppPayload(repo="acme-api", branch="develop", provider="antigravity", model="gemini-helium")
            )
            res1 = coord.execute_launch_request(req1.request_id)
            self.assertEqual(res1.request.status, "ready")
            self.assertEqual(res1.app.repo, "my-org/acme-api")
            self.assertEqual(res1.app.branch, "develop")
            self.assertEqual(res1.app.repo_base_path, "/root/acme-api")
            self.assertEqual(
                res1.app.workspace_path, "/root/.t3/worktrees/acme-api/wt-1"
            )
            self.assertIsNone(res1.app.dev_port)
            self.assertEqual(res1.app.thread_id, "idle-thread-1")

            # Verify token never leaked into command args, only stdin
            for cmd, _ in sb.calls:
                self.assertNotIn("ghp_tok123", " ".join(cmd))
            self.assertFalse(
                any(c[:3] == ("t3", "thread", "start") for c, _ in sb.calls)
            )
            self.assertFalse(
                any(c[:3] == ("t3", "thread", "send") for c, _ in sb.calls)
            )
            self.assertTrue(any(c[:2] == ("node", "-e") for c, _ in sb.calls))
            # Dependency installation is skipped when web_app is unchecked
            self.assertFalse(any("pnpm-lock.yaml" in " ".join(c) for c, _ in sb.calls))
            vault_calls = [
                stdin
                for c, stdin in sb.calls
                if stdin
                and "SECRET_KEY=xyz"
                in base64.b64decode(
                    json.loads(stdin).get("dotenv_b64", "") or "e30="
                ).decode("utf-8", "ignore")
                if c[:2] == ("python3", "-c") and "encoded_bundle" in stdin
            ]
            self.assertEqual(len(vault_calls), 1)

            # Re-opening same repo creates a second worktree on the shared /root/acme-api base checkout,
            # installs dependencies inside the worktree only because web_app=True, and sends prompt via thread send
            app2, req2 = coord.create_and_dispatch(
                CreateAppPayload(
                    repo="my-org/acme-api",
                    prompt="Run dev server",
                    web_app=True,
                    sandbox_id=res1.app.sandbox_id,
                    provider="antigravity",
                    model="gemini-helium",
                )
            )
            res2 = coord.execute_launch_request(req2.request_id)
            self.assertEqual(mock_launch.call_count, 1)
            self.assertEqual(res2.app.repo_base_path, "/root/acme-api")
            self.assertEqual(
                res2.app.workspace_path, "/root/.t3/worktrees/acme-api/wt-2"
            )
            self.assertEqual(res2.app.dev_port, 3001)
            self.assertFalse(
                any("chore: bind web dev port" in " ".join(c) for c, _ in sb.calls)
            )
            dep_cmds = [
                " ".join(c) for c, _ in sb.calls if "pnpm-lock.yaml" in " ".join(c)
            ]
            self.assertEqual(len(dep_cmds), 1)
            self.assertIn("/root/.t3/worktrees/acme-api/wt-2", dep_cmds[0])
            t_send = next(
                (c, s) for c, s in sb.calls if c[:3] == ("t3", "thread", "send")
            )
            self.assertEqual(t_send[0][3], "idle-thread-2")
            self.assertIn("/root/.t3/worktrees/acme-api/wt-2", t_send[1])
            self.assertIn("PORT=3001", t_send[1])

    def test_idle_thread_fallback_and_webapp_false_skips_port(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = FactoryStateStore(root_dir=Path(tmpdir))
            sb = _RepoFakeSandbox("sb-fallback", fail_idle_ws=True)
            coord = LaunchCoordinator(
                store=store,
                launch_fn=MagicMock(
                    return_value=(
                        sb,
                        LaunchResponse(
                            sandbox_id="sb-fallback",
                            app_name="builder-sandbox",
                            sandbox_name="builder-fb",
                            t3_url="https://ta-fb-3775.w.modal.host",
                        ),
                    )
                ),
                resolve_bundle_fn=MagicMock(return_value=None),
                env={"GH_ORG_NAME": "my-org", "GH_TOKEN": "ghp_tok"},
            )

            _, req_repo = coord.create_and_dispatch(
                CreateAppPayload(repo="my-org/cli-tool", provider="antigravity", model="gemini-helium")
            )
            res_repo = coord.execute_launch_request(req_repo.request_id)
            self.assertEqual(res_repo.request.status, "ready")
            t_fb = next(
                (c, s) for c, s in sb.calls if c[:3] == ("t3", "thread", "start")
            )
            self.assertEqual(t_fb[1], GENERIC_REPO_OPEN_PROMPT)

            _, req_noweb = coord.create_and_dispatch(
                CreateAppPayload(
                    prompt="Build Python CLI", template="nextjs", web_app=False,
                    provider="antigravity", model="gemini-helium",
                )
            )
            res_noweb = coord.execute_launch_request(req_noweb.request_id)
            self.assertIsNone(res_noweb.app.dev_port)
            t_noweb = [s for c, s in sb.calls if c[:3] == ("t3", "thread", "start")][-1]
            self.assertEqual(t_noweb, "Build Python CLI")

    def test_github_repo_routes_and_dashboard_html(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = FactoryStateStore(root_dir=Path(tmpdir))
            fetch_mock = MagicMock(
                return_value=[
                    CachedGitHubRepo(
                        full_name="my-org/web-app",
                        name="web-app",
                        owner="my-org",
                        default_branch="main",
                    )
                ]
            )
            coord = LaunchCoordinator(
                store=store,
                fetch_github_repos_fn=fetch_mock,
                env={"GH_ORG_NAME": "my-org", "GH_TOKEN": "ghp_test"},
            )
            set_coordinator_factory(lambda: coord)
            set_launch_dispatcher(lambda _req_id: None)
            try:
                with patch.dict(
                    os.environ, {"WEB_UI_USERNAME": "u", "WEB_UI_PASSWORD": "p"}
                ):
                    auth = base64.b64encode(b"u:p").decode("utf-8")
                    client = TestClient(
                        web_router_app, headers={"Authorization": f"Basic {auth}"}
                    )

                    # GET never calls GitHub
                    cached = client.get("/api/github/repos")
                    self.assertEqual(cached.status_code, 200)
                    self.assertEqual(cached.json()["repos"], [])
                    fetch_mock.assert_not_called()

                    # POST refresh calls GitHub and persists cache
                    refreshed = client.post("/api/github/repos/refresh")
                    self.assertEqual(refreshed.status_code, 200)
                    self.assertEqual(len(refreshed.json()["repos"]), 1)
                    fetch_mock.assert_called_once_with("my-org", "ghp_test")

                    # Subsequent GET reads persisted cache without calling GitHub again
                    cached_after = client.get("/api/github/repos")
                    self.assertEqual(len(cached_after.json()["repos"]), 1)
                    fetch_mock.assert_called_once()

                    # Launch empty-prompt repo through the coordinator; POST /api/apps is retired (ADR 0239).
                    created_app, _ = coord.create_and_dispatch(
                        CreateAppPayload(repo="my-org/web-app", branch="main", web_app=False)
                    )
                    self.assertEqual(created_app.repo, "my-org/web-app")
                    self.assertFalse(created_app.web_app)

                    root_res = client.get("/")
                    self.assertEqual(root_res.status_code, 200)

                    web_root = (
                        Path(__file__).resolve().parents[3]
                        / "dashboard"
                        / "apps"
                        / "web"
                    )
                    builder_tsx = (web_root / "app" / "page.tsx").read_text(
                        encoding="utf-8"
                    )
                    settings_ts = (
                        web_root / "lib" / "dashboard" / "factory-settings.ts"
                    ).read_text(encoding="utf-8")
                    # ADR 0239: the Builder page is retired; "/" redirects to /sandboxes and its repo picker is gone.
                    self.assertIn('redirect("/sandboxes")', builder_tsx)
                    self.assertNotIn("github-repos-panel", builder_tsx)
                    self.assertNotIn("refresh-github-repos-btn", builder_tsx)
                    self.assertNotIn("builder-webapp-checkbox", builder_tsx)
                    self.assertIn("/api/github/repos/refresh", settings_ts)
            finally:
                set_coordinator_factory(None)
                set_launch_dispatcher(None)
