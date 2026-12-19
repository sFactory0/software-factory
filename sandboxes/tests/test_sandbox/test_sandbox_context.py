"""`check-sf --context` is a read-only answer to "where am I, and which code and Python run here?" (ADR 0190)."""

from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import pytest

from shared import sandbox_context

pytestmark = pytest.mark.slow_sandbox


def _git(*args: str, cwd: Path) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def _repository(root: Path) -> Path:
    root.mkdir()
    _git("init", "-b", "main", cwd=root)
    _git("config", "user.name", "Test", cwd=root)
    _git("config", "user.email", "test@example.com", cwd=root)
    (root / "README.md").write_text("context\n")
    _git("add", "README.md", cwd=root)
    _git("commit", "-m", "initial", cwd=root)
    return root


def _worktree(main: Path, path: Path, branch: str = "feature") -> Path:
    _git("worktree", "add", "-b", branch, str(path), cwd=main)
    return path


def _environment(**values: str) -> dict[str, str]:
    return {"PATH": os.environ.get("PATH", "/bin:/usr/bin"), **values}


def _run_main(argv: list[str], env: dict[str, str]) -> tuple[int, str]:
    output = io.StringIO()
    with patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(output):
        code = sandbox_context.main(argv)
    return code, output.getvalue()


class ContextReportTests(unittest.TestCase):
    def test_a_linked_worktree_is_distinct_from_its_main_checkout(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            main = _repository(root / "main")
            linked = _worktree(main, root / "linked")
            python = linked / ".venv" / "bin" / "python"
            python.parent.mkdir(parents=True)
            python.symlink_to(sys.executable)
            version = root / "version.json"
            version.write_text(json.dumps({"commit": "a" * 40, "target_dir": str(main)}))

            report = sandbox_context.gather(
                cwd=linked,
                env=_environment(ENABLE_T3="1"),
                version_file=version,
            )

            self.assertTrue(report["repository"]["linked"])
            self.assertEqual(report["repository"]["worktree"], str(linked))
            self.assertEqual(report["repository"]["main_checkout"], str(main))
            self.assertEqual(report["repository"]["target_dir"], str(main))
            self.assertEqual(report["python"]["selected"], str(python))
            self.assertEqual(report["python"]["selected_source"], "nearest Worktree Virtualenv")
            self.assertFalse(report["python"]["created_by_check"])

    def test_a_missing_worktree_venv_is_reported_without_creating_one(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            main = _repository(root / "main")
            linked = _worktree(main, root / "linked")
            marker = root / "bootstrap-called"
            binary = root / "bin"
            binary.mkdir()
            bootstrap = binary / "repo-bootstrap"
            bootstrap.write_text(f"#!/bin/sh\ntouch {marker}\n")
            bootstrap.chmod(0o755)
            env = _environment(PATH=f"{binary}:/usr/bin:/bin", ENABLE_MODAL="1")

            report = sandbox_context.gather(cwd=linked, env=env, version_file=root / "absent.json")

            self.assertFalse(marker.exists())
            self.assertFalse((linked / ".venv").exists())
            self.assertIsNone(report["python"]["worktree_venv"])
            self.assertNotEqual(report["python"]["selected"], None)
            self.assertFalse(report["python"]["selected"].startswith(str(linked / ".venv")))

    def test_secret_values_never_reach_the_human_or_json_report(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            main = _repository(root / "main")
            secrets = {
                "GH_TOKEN": "ghp_SECRET_SENTINEL",
                "RESOURCE_PLANE_ADMIN_TOKEN": "tok_SECRET_SENTINEL",
            }
            env = _environment(
                **secrets,
                FACTORY_CREDENTIAL_SOURCES=json.dumps({
                    "GH_TOKEN": "dashboard",
                    "RESOURCE_PLANE_ADMIN_TOKEN": "dashboard",
                }),
            )

            report = sandbox_context.gather(cwd=main, env=env, version_file=root / "absent.json")
            human = sandbox_context.format_context(report)
            encoded = json.dumps(report)

            for value in secrets.values():
                self.assertNotIn(value, human)
                self.assertNotIn(value, encoded)
            sources = {item["name"]: item["source"] for item in report["credentials"]["items"]}
            self.assertEqual(sources["GH_TOKEN"], "dashboard")
            self.assertEqual(sources["RESOURCE_PLANE_ADMIN_TOKEN"], "dashboard")

    def test_the_workstation_context_is_reused_instead_of_rederived(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            main = _repository(root / "main")
            context = root / "workstation.json"
            context.write_text(json.dumps({
                "kind": "modal-vm-sandbox",
                "label": "Modal VM Sandbox",
                "backend": "modal",
                "isolation": "vm",
                "capabilities": ["docker", "t3"],
                "access": {"github": "available"},
                "unknown": [],
            }))
            report = sandbox_context.gather(
                cwd=main,
                env=_environment(WORKSTATION_CONTEXT_FILE=str(context)),
                version_file=root / "absent.json",
            )
            self.assertEqual(report["workstation"]["kind"], "modal-vm-sandbox")
            self.assertEqual(report["sandbox"]["runtime"], "Modal VM Sandbox")
            self.assertFalse(any("Workstation Context" in item for item in report["unknowns"]))

    def test_the_launch_record_supplies_snapshot_lineage_and_persistence(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            main = _repository(root / "main")
            version = root / "version.json"
            version.write_text(json.dumps({
                "origin_commit": "origin-sha",
                "resumed_commit": "resumed-sha",
                "resumed_at": "2026-12-12T00:00:00Z",
                "target_dir": str(main),
            }))

            report = sandbox_context.gather(
                cwd=main,
                env=_environment(ENABLE_T3_PERSISTENCE="1"),
                version_file=version,
            )

            self.assertEqual(report["repository"]["version"]["target_dir"], str(main))
            self.assertTrue(report["persistence"]["snapshot_resumed"])
            self.assertEqual(report["persistence"]["lineage"]["origin_commit"], "origin-sha")
            self.assertEqual(report["persistence"]["lineage"]["resumed_commit"], "resumed-sha")
            self.assertIn("usage records only", " ".join(report["persistence"]["boundaries"]))

    def test_a_directory_outside_git_is_reported_as_unknown_not_raised(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            report = sandbox_context.gather(
                cwd=Path(tmpdir),
                env=_environment(),
                version_file=Path(tmpdir) / "absent.json",
            )
            text = sandbox_context.format_context(report)
            self.assertFalse(report["repository"]["inside"])
            self.assertIn("not inside a Git worktree", " ".join(report["unknowns"]))
            self.assertIn("Working directory", text)

    def test_an_old_record_without_target_dir_is_an_explicit_unknown(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            main = _repository(root / "main")
            version = root / "version.json"
            version.write_text(json.dumps({"commit": "a" * 40}))

            report = sandbox_context.gather(cwd=main, env=_environment(), version_file=version)

            self.assertTrue(any("target_dir" in item for item in report["unknowns"]))


    def test_unreadable_t3_storage_is_reported_unknown_not_raised(self):
        import tempfile

        class Unreadable:
            def __str__(self):
                return "/root/.t3-storage"

            def exists(self):
                raise PermissionError(13, "Permission denied", "/root/.t3-storage")

        with tempfile.TemporaryDirectory() as tmpdir, patch.object(sandbox_context, "T3_STORAGE", Unreadable()):
            report = sandbox_context.gather(
                cwd=Path(tmpdir), env=_environment(), version_file=Path(tmpdir) / "absent.json"
            )

        self.assertIsNone(report["persistence"]["t3_storage"]["present"])
        self.assertIsNone(report["persistence"]["t3_storage"]["mounted"])
        text = sandbox_context.format_context(report)
        self.assertIn("/root/.t3-storage (unknown)", text)


class ProvenanceOutputTests(unittest.TestCase):
    def test_comparison_url_requires_an_organization_and_never_doubles_the_slash(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            version = Path(tmpdir) / "absent.json"
            unset = {"PATH": os.environ.get("PATH", "/bin:/usr/bin"), "SOFTWARE_FACTORY_COMMIT": "abc123"}
            code, text = _run_main(["--version-file", str(version)], unset)
            self.assertEqual(code, 0)
            self.assertIn("Comparison URL unavailable (GH_ORG_NAME is not set).", text)
            self.assertNotIn("https://github.com//software-factory/compare/", text)

            configured = {**unset, "GH_ORG_NAME": "example-org"}
            code, text = _run_main(["--version-file", str(version)], configured)
            self.assertEqual(code, 0)
            self.assertIn("https://github.com/example-org/software-factory/compare/abc123...main", text)

    def test_json_mode_is_machine_readable_and_marked_with_a_schema(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            main = _repository(root / "main")
            version = root / "version.json"
            version.write_text(json.dumps({"commit": "a" * 40, "target_dir": str(main)}))

            code, text = _run_main(["--json", "--version-file", str(version)], _environment())
            self.assertEqual(code, 0)
            report = json.loads(text)
            self.assertEqual(report["schema"], sandbox_context.SCHEMA)
            self.assertEqual(report["repository"]["target_dir"], str(main))


class DiagnosticWiringTests(unittest.TestCase):
    def test_check_modal_asks_the_context_report_for_the_selected_environment(self):
        stage = (
            Path(__file__).resolve().parents[2]
            / "shared"
            / "startup.d"
            / "tooling"
            / "30-modal.sh"
        ).read_text(encoding="utf-8")
        self.assertIn("check-software-factory --python", stage)
        self.assertNotIn('"$VENV_DIR/bin/python3" --version\n', stage)


if __name__ == "__main__":
    unittest.main()
