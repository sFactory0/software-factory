"""App Template staging, startup, and isolated create-app checks."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock

import pytest

from shared.image import stage_app_template_into_image
from startup_support import inlined_startup


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


class TestCreateAppWorkspace(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.temp_dir.name)
        self.factory_root = _repo_root()

    def tearDown(self):
        self.temp_dir.cleanup()

    @pytest.fixture(autouse=True)
    def _app_template(self, app_template):
        self.app_template = app_template

    def test_stage_app_template_into_image_stages_blueprint_and_filtered_skills(self):
        mock_img = MagicMock()
        mock_img.add_local_dir.return_value = mock_img
        mock_img.add_local_file.return_value = mock_img

        out = stage_app_template_into_image(
            mock_img,
            template_dir=self.app_template,
            factory_root=self.factory_root,
        )
        self.assertIs(out, mock_img)
        remote_targets = [call.args[1] for call in mock_img.add_local_dir.call_args_list]
        self.assertIn("/opt/app-template", remote_targets)
        self.assertIn("/opt/app-template/_skills_source/.agents/skills", remote_targets)
        self.assertIn("/opt/app-template/_skills_source/docs/agents", remote_targets)

        skills_call = next(
            c
            for c in mock_img.add_local_dir.call_args_list
            if c.args[1] == "/opt/app-template/_skills_source/.agents/skills"
        )
        ignore_fn = skills_call.kwargs["ignore"]
        self.assertFalse(ignore_fn(Path("pr/SKILL.md")))
        self.assertFalse(ignore_fn(Path("detailed-questions/SKILL.md")))
        self.assertTrue(ignore_fn(Path("grilling/SKILL.md")))
        self.assertTrue(ignore_fn(Path("modal/SKILL.md")))
        self.assertTrue(ignore_fn(Path("close-modal-sandboxes/SKILL.md")))

    def test_startup_sh_caches_resource_plane_ca_and_includes_create_app_precedence(
        self,
    ):
        startup_sh = inlined_startup()
        content = startup_sh.read_text(encoding="utf-8")
        self.assertIn("create-app", content)
        self.assertIn("/root/.config/resource-plane/ca.crt", content)
        self.assertIn("/api/ca.crt", content)

    def test_create_app_runs_from_isolated_bin_path_without_third_party_packages(self):
        # Verify create_app local scaffold succeeds when modal/pydantic are absent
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
            env={**os.environ, "APP_TEMPLATE_DIR": str(self.app_template)},
        )
        self.assertEqual(res.returncode, 0, f"stderr:\n{res.stderr}\nstdout:\n{res.stdout}")
        self.assertTrue((target_app / "apps" / "web" / "package.json").is_file())
