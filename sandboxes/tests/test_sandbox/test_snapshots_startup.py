"""Startup script snapshot-resume tests for Modal Sandboxes."""

import json
import os
from pathlib import Path
import subprocess
import unittest
import pytest

from startup_support import (
    assert_startup_isolated,
    host_etc_state,
    inlined_startup,
    prepare_startup_fake_root,
    render_startup,
)

pytestmark = pytest.mark.slow_sandbox


class TestStartupScriptResume(unittest.TestCase):
    def setUp(self):
        self.repo_root = Path(__file__).resolve().parents[2]
        self.startup_sh = inlined_startup()

    def test_startup_script_execution_on_resume(self):
        import tempfile

        host_before = host_etc_state()
        with tempfile.TemporaryDirectory() as tmpdir:
            fake = prepare_startup_fake_root(Path(tmpdir))
            fake_root = fake.root
            fake_repo = fake_root / "test-repo"
            fake_repo.mkdir()
            (fake_repo / ".git").mkdir()
            (fake_repo / "pnpm-lock.yaml").write_text("lockfile")

            (fake.bin_dir / "sshd").write_text("#!/bin/sh\nexit 0\n")
            (fake.bin_dir / "pnpm").write_text("#!/bin/sh\necho 'PNPM CALLED' >&2\nexit 1\n")
            (fake.bin_dir / "git").write_text("#!/bin/sh\necho 'GIT CALLED' >&2\nexit 1\n")
            for cmd in ["sshd", "pnpm", "git"]:
                (fake.bin_dir / cmd).chmod(0o755)

            run_script = render_startup(fake, startup_sh=self.startup_sh)
            test_script = f"""
            export HOME="{fake_root}"
            export RESUME_SNAPSHOT="1"
            unset GH_REPO VIRTUAL_ENV
            export ENABLE_CLOUDFLARE="0"
            export ENABLE_T3="0"
            export ENABLE_ANTIGRAVITY="0"
            export ENABLE_OPENCODE="0"
            export ENABLE_MODAL="0"
            export ENABLE_SOPS="0"
            export ENABLE_PI="0"
            export ENABLE_REACT_NATIVE="0"
            export ENABLE_HERDR="0"
            export PATH="{fake.bin_dir}:$PATH"
            bash "{run_script}"
            """
            res = subprocess.run(
                ["bash", "-c", test_script],
                capture_output=True,
                text=True,
                env={"PATH": os.environ["PATH"], "LANG": "C"},
            )
            self.assertEqual(res.returncode, 0, f"startup.sh failed: {res.stderr}\nstdout: {res.stdout}")
            self.assertIn("Resuming from filesystem snapshot", res.stdout)
            self.assertNotIn("PNPM CALLED", res.stderr)
            self.assertNotIn("GIT CALLED", res.stderr)
            self.assertIn(f"Workspace resolved to {fake_repo}", res.stdout)
            record = json.loads((fake.etc / "software-factory-version.json").read_text())
            self.assertEqual(record["target_dir"], str(fake_repo))
            self.assertIn("resumed_commit", record)
            self.assertNotIn("Warning: Failed to write", res.stderr)
            assert_startup_isolated(fake, host_before, workspace=fake_repo)

    def test_startup_script_prefers_saved_target_dir_on_resume(self):
        import tempfile

        host_before = host_etc_state()
        with tempfile.TemporaryDirectory() as tmpdir:
            fake = prepare_startup_fake_root(Path(tmpdir))
            fake_root = fake.root

            # Create a directory that comes first alphabetically
            alpha_first = fake_root / "a-repo"
            alpha_first.mkdir()
            (alpha_first / ".git").mkdir()

            real_repo = fake_root / "my-target-project"
            real_repo.mkdir()
            (real_repo / ".git").mkdir()

            (fake_root / ".workspace-target-dir").write_text(str(real_repo))

            (fake.bin_dir / "sshd").write_text("#!/bin/sh\nexit 0\n")
            (fake.bin_dir / "pnpm").write_text("#!/bin/sh\nexit 0\n")
            (fake.bin_dir / "git").write_text("#!/bin/sh\nexit 0\n")
            for cmd in ["sshd", "pnpm", "git"]:
                (fake.bin_dir / cmd).chmod(0o755)

            run_script = render_startup(fake, startup_sh=self.startup_sh)
            test_script = f"""
            export HOME="{fake_root}"
            export RESUME_SNAPSHOT="1"
            unset GH_REPO VIRTUAL_ENV
            export ENABLE_CLOUDFLARE="0"
            export ENABLE_T3="0"
            export ENABLE_ANTIGRAVITY="0"
            export ENABLE_OPENCODE="0"
            export ENABLE_MODAL="0"
            export ENABLE_SOPS="0"
            export ENABLE_PI="0"
            export ENABLE_REACT_NATIVE="0"
            export ENABLE_HERDR="0"
            export PATH="{fake.bin_dir}:$PATH"
            bash "{run_script}"
            """
            res = subprocess.run(
                ["bash", "-c", test_script],
                capture_output=True,
                text=True,
                env={"PATH": os.environ["PATH"], "LANG": "C"},
            )
            self.assertEqual(res.returncode, 0, f"startup.sh failed: {res.stderr}\nstdout: {res.stdout}")
            self.assertIn(f"Workspace resolved to {real_repo}", res.stdout)
            assert_startup_isolated(fake, host_before, workspace=real_repo)

    def test_startup_script_ignores_backup_directories_on_resume(self):
        import tempfile

        host_before = host_etc_state()
        with tempfile.TemporaryDirectory() as tmpdir:
            fake = prepare_startup_fake_root(Path(tmpdir))
            fake_root = fake.root

            # Backup directory that sorts before the main project
            backup_repo = fake_root / "repo-backups"
            backup_repo.mkdir()
            (backup_repo / ".git").mkdir()

            main_repo = fake_root / "software-factory"
            main_repo.mkdir()
            (main_repo / ".git").mkdir()

            (fake.bin_dir / "sshd").write_text("#!/bin/sh\nexit 0\n")
            (fake.bin_dir / "pnpm").write_text("#!/bin/sh\nexit 0\n")
            (fake.bin_dir / "git").write_text("#!/bin/sh\nexit 0\n")
            for cmd in ["sshd", "pnpm", "git"]:
                (fake.bin_dir / cmd).chmod(0o755)

            run_script = render_startup(fake, startup_sh=self.startup_sh)
            test_script = f"""
            export HOME="{fake_root}"
            export RESUME_SNAPSHOT="1"
            unset GH_REPO VIRTUAL_ENV
            export ENABLE_CLOUDFLARE="0"
            export ENABLE_T3="0"
            export ENABLE_ANTIGRAVITY="0"
            export ENABLE_OPENCODE="0"
            export ENABLE_MODAL="0"
            export ENABLE_SOPS="0"
            export ENABLE_PI="0"
            export ENABLE_REACT_NATIVE="0"
            export ENABLE_HERDR="0"
            export PATH="{fake.bin_dir}:$PATH"
            bash "{run_script}"
            """
            res = subprocess.run(
                ["bash", "-c", test_script],
                capture_output=True,
                text=True,
                env={"PATH": os.environ["PATH"], "LANG": "C"},
            )
            self.assertEqual(res.returncode, 0, f"startup.sh failed: {res.stderr}\nstdout: {res.stdout}")
            self.assertIn(f"Workspace resolved to {main_repo}", res.stdout)
            assert_startup_isolated(fake, host_before, workspace=main_repo)
