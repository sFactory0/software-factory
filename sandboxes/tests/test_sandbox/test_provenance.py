"""Unit tests for software-factory git identity and provenance resolution."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from sandbox.provenance import (
    factory_repository_identity,
    resolve_host_git_identity,
    resolve_host_software_factory_provenance,
    resolve_launch_repository,
)


class TestHostGitIdentityResolution(unittest.TestCase):
    def test_resolve_from_git_author_env(self):
        with patch.dict(os.environ, {"GIT_AUTHOR_NAME": "Alice", "GIT_AUTHOR_EMAIL": "alice@example.com"}):
            ident = resolve_host_git_identity()
            self.assertEqual(ident.get("GIT_AUTHOR_NAME"), "Alice")
            self.assertEqual(ident.get("GIT_AUTHOR_EMAIL"), "alice@example.com")
            self.assertEqual(ident.get("DEFAULT_GIT_NAME"), "Alice")
            self.assertEqual(ident.get("DEFAULT_GIT_EMAIL"), "alice@example.com")

    def test_resolve_from_default_git_env(self):
        empty_env = {
            "GIT_AUTHOR_NAME": "", "GIT_AUTHOR_EMAIL": "",
            "GIT_COMMITTER_NAME": "", "GIT_COMMITTER_EMAIL": "",
            "DEFAULT_GIT_NAME": "Default User", "DEFAULT_GIT_EMAIL": "default@example.com",
        }
        with patch.dict(os.environ, empty_env, clear=False):
            ident = resolve_host_git_identity()
            self.assertEqual(ident.get("GIT_AUTHOR_NAME"), "Default User")
            self.assertEqual(ident.get("GIT_AUTHOR_EMAIL"), "default@example.com")
            self.assertEqual(ident.get("DEFAULT_GIT_NAME"), "Default User")
            self.assertEqual(ident.get("DEFAULT_GIT_EMAIL"), "default@example.com")

    def test_resolve_from_dotenv_file(self):
        with tempfile.TemporaryDirectory() as td:
            repo_root = Path(td)
            (repo_root / ".env").write_text("DEFAULT_GIT_NAME=DotenvUser\nDEFAULT_GIT_EMAIL=dotenv@example.com\n")
            empty_env = {
                "GIT_AUTHOR_NAME": "", "GIT_AUTHOR_EMAIL": "",
                "GIT_COMMITTER_NAME": "", "GIT_COMMITTER_EMAIL": "",
                "DEFAULT_GIT_NAME": "", "DEFAULT_GIT_EMAIL": "",
            }
            with patch.dict(os.environ, empty_env, clear=False):
                ident = resolve_host_git_identity(repo_root=repo_root)
                self.assertEqual(ident.get("DEFAULT_GIT_NAME"), "DotenvUser")
                self.assertEqual(ident.get("DEFAULT_GIT_EMAIL"), "dotenv@example.com")

    @patch("subprocess.run")
    def test_resolve_empty_when_unconfigured(self, mock_run):
        mock_run.return_value = MagicMock(returncode=1, stdout="")
        with tempfile.TemporaryDirectory() as td:
            repo_root = Path(td)
            empty_env = {
                "GIT_AUTHOR_NAME": "", "GIT_AUTHOR_EMAIL": "",
                "GIT_COMMITTER_NAME": "", "GIT_COMMITTER_EMAIL": "",
                "DEFAULT_GIT_NAME": "", "DEFAULT_GIT_EMAIL": "",
            }
            with patch.dict(os.environ, empty_env, clear=False):
                ident = resolve_host_git_identity(repo_root=repo_root)
                self.assertEqual(ident, {})


class TestSoftwareFactoryProvenanceResolution(unittest.TestCase):
    def test_resolve_provenance_from_env_when_no_git(self):
        with tempfile.TemporaryDirectory() as td:
            non_git_root = Path(td)
            env_dict = {
                "SOFTWARE_FACTORY_COMMIT": "1111222233334444555566667777888899990000",
                "SOFTWARE_FACTORY_COMMIT_SHORT": "1111222",
                "SOFTWARE_FACTORY_REF": "release-v2",
                "SOFTWARE_FACTORY_DIRTY": "1",
            }
            with patch.dict(os.environ, env_dict, clear=False):
                prov = resolve_host_software_factory_provenance(repo_root=non_git_root)
                self.assertEqual(prov["SOFTWARE_FACTORY_COMMIT"], "1111222233334444555566667777888899990000")
                self.assertEqual(prov["SOFTWARE_FACTORY_COMMIT_SHORT"], "1111222")
                self.assertEqual(prov["SOFTWARE_FACTORY_REF"], "release-v2")
                self.assertEqual(prov["SOFTWARE_FACTORY_DIRTY"], "1")

    def test_resolve_provenance_force_env_overrides_git(self):
        env_dict = {
            "SOFTWARE_FACTORY_FORCE_ENV": "1",
            "SOFTWARE_FACTORY_COMMIT": "force1111222233334444555566667777888899990000",
            "SOFTWARE_FACTORY_COMMIT_SHORT": "force11",
            "SOFTWARE_FACTORY_REF": "release-forced",
            "SOFTWARE_FACTORY_DIRTY": "1",
        }
        with patch.dict(os.environ, env_dict, clear=False):
            prov = resolve_host_software_factory_provenance()
            self.assertEqual(prov["SOFTWARE_FACTORY_COMMIT"], "force1111222233334444555566667777888899990000")
            self.assertEqual(prov["SOFTWARE_FACTORY_COMMIT_SHORT"], "force11")
            self.assertEqual(prov["SOFTWARE_FACTORY_REF"], "release-forced")
            self.assertEqual(prov["SOFTWARE_FACTORY_DIRTY"], "1")

    @patch("subprocess.run")
    def test_resolve_provenance_git_takes_precedence_over_ambient_env(self, mock_run):
        def fake_run(cmd, **kwargs):
            res = MagicMock()
            res.returncode = 0
            if cmd == ["git", "rev-parse", "HEAD"]:
                res.stdout = "241b6d39b4002b420dd1636bc2e884c1ead26c41\n"
            elif cmd == ["git", "rev-parse", "--short", "HEAD"]:
                res.stdout = "241b6d3\n"
            elif cmd == ["git", "symbolic-ref", "--short", "HEAD"]:
                res.stdout = "main\n"
            elif cmd == ["git", "status", "--porcelain"]:
                res.stdout = ""
            else:
                res.stdout = ""
            return res

        mock_run.side_effect = fake_run

        stale_env = {
            "SOFTWARE_FACTORY_COMMIT": "stale32be7e4e59d0bca4681ac3878182e19c9125f989",
            "SOFTWARE_FACTORY_COMMIT_SHORT": "stale32",
            "SOFTWARE_FACTORY_REF": "stale-branch",
            "SOFTWARE_FACTORY_DIRTY": "1",
        }
        with patch.dict(os.environ, stale_env, clear=False):
            prov = resolve_host_software_factory_provenance()
            self.assertEqual(prov["SOFTWARE_FACTORY_COMMIT"], "241b6d39b4002b420dd1636bc2e884c1ead26c41")
            self.assertEqual(prov["SOFTWARE_FACTORY_COMMIT_SHORT"], "241b6d3")
            self.assertEqual(prov["SOFTWARE_FACTORY_REF"], "main")
            self.assertEqual(prov["SOFTWARE_FACTORY_DIRTY"], "0")

    @patch("subprocess.run")
    def test_resolve_provenance_from_git_dirty(self, mock_run):
        def fake_run(cmd, **kwargs):
            res = MagicMock()
            res.returncode = 0
            if cmd == ["git", "rev-parse", "HEAD"]:
                res.stdout = "9999999999999999999999999999999999999999\n"
            elif cmd == ["git", "rev-parse", "--short", "HEAD"]:
                res.stdout = "9999999\n"
            elif cmd == ["git", "symbolic-ref", "--short", "HEAD"]:
                res.stdout = "main\n"
            elif cmd == ["git", "status", "--porcelain"]:
                res.stdout = " M shared/startup.sh\n"
            else:
                res.stdout = ""
            return res

        mock_run.side_effect = fake_run

        empty_env = {
            "SOFTWARE_FACTORY_COMMIT": "",
            "SOFTWARE_FACTORY_COMMIT_SHORT": "",
            "SOFTWARE_FACTORY_REF": "",
            "SOFTWARE_FACTORY_DIRTY": "",
        }
        with patch.dict(os.environ, empty_env, clear=False):
            prov = resolve_host_software_factory_provenance()
            self.assertEqual(prov["SOFTWARE_FACTORY_COMMIT"], "9999999999999999999999999999999999999999")
            self.assertEqual(prov["SOFTWARE_FACTORY_COMMIT_SHORT"], "9999999")
            self.assertEqual(prov["SOFTWARE_FACTORY_REF"], "main")
            self.assertEqual(prov["SOFTWARE_FACTORY_DIRTY"], "1")

    @patch("subprocess.run")
    def test_resolve_provenance_ignores_unknown_sentinel_in_env(self, mock_run):
        def fake_run(cmd, **kwargs):
            res = MagicMock()
            res.returncode = 0
            if cmd == ["git", "rev-parse", "HEAD"]:
                res.stdout = "aabbcc1234567890aabbcc1234567890aabbcc12\n"
            elif cmd == ["git", "rev-parse", "--short", "HEAD"]:
                res.stdout = "aabbcc1\n"
            elif cmd == ["git", "symbolic-ref", "--short", "HEAD"]:
                res.stdout = "main\n"
            elif cmd == ["git", "status", "--porcelain"]:
                res.stdout = ""
            else:
                res.stdout = ""
            return res

        mock_run.side_effect = fake_run

        unknown_env = {
            "SOFTWARE_FACTORY_COMMIT": "unknown",
            "SOFTWARE_FACTORY_COMMIT_SHORT": "unknown",
            "SOFTWARE_FACTORY_REF": "unknown",
            "SOFTWARE_FACTORY_DIRTY": "0",
        }
        with patch.dict(os.environ, unknown_env, clear=False):
            prov = resolve_host_software_factory_provenance()
            self.assertEqual(prov["SOFTWARE_FACTORY_COMMIT"], "aabbcc1234567890aabbcc1234567890aabbcc12")
            self.assertEqual(prov["SOFTWARE_FACTORY_COMMIT_SHORT"], "aabbcc1")
            self.assertEqual(prov["SOFTWARE_FACTORY_REF"], "main")
            self.assertEqual(prov["SOFTWARE_FACTORY_DIRTY"], "0")

    @patch("subprocess.run")
    def test_resolve_provenance_fallback_on_git_failure(self, mock_run):
        mock_run.side_effect = RuntimeError("git not found")

        empty_env = {
            "SOFTWARE_FACTORY_COMMIT": "",
            "SOFTWARE_FACTORY_COMMIT_SHORT": "",
            "SOFTWARE_FACTORY_REF": "",
            "SOFTWARE_FACTORY_DIRTY": "",
        }
        with patch.dict(os.environ, empty_env, clear=False):
            prov = resolve_host_software_factory_provenance()
            self.assertEqual(prov["SOFTWARE_FACTORY_COMMIT"], "unknown")
            self.assertEqual(prov["SOFTWARE_FACTORY_COMMIT_SHORT"], "unknown")
            self.assertEqual(prov["SOFTWARE_FACTORY_REF"], "unknown")
            self.assertEqual(prov["SOFTWARE_FACTORY_DIRTY"], "0")


class TestLaunchRepositoryResolution(unittest.TestCase):
    def test_bare_repository_on_host_names_the_github_organization_connection(self):
        with self.assertRaises(ValueError) as caught:
            resolve_launch_repository("software-factory", default_org=None, on_factory_host=True)
        message = str(caught.exception)
        self.assertIn("no GitHub organization is connected", message)
        self.assertIn("connect a GitHub Organization in Factory Settings → Connections", message)
        self.assertNotIn("GH_ORG_NAME", message)

    def test_bare_repository_off_host_keeps_the_gh_org_name_guidance(self):
        with self.assertRaises(ValueError) as caught:
            resolve_launch_repository("software-factory", default_org=None)
        message = str(caught.exception)
        self.assertIn("GH_ORG_NAME is not set", message)
        self.assertNotIn("GitHub Organization", message)

    def test_factory_repository_identity_reads_only_gh_org_name_from_env(self):
        with patch.dict(os.environ, {"GH_ORG": "legacy-org"}, clear=True):
            self.assertIsNone(factory_repository_identity())
        with patch.dict(os.environ, {"GH_ORG": "legacy-org", "GH_ORG_NAME": "acme"}, clear=True):
            self.assertEqual(factory_repository_identity(), "acme/software-factory")


if __name__ == "__main__":
    unittest.main()
