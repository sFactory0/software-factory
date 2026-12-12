"""Modal image and binary patching tests for T3 Code integration."""

import ast
import base64
from pathlib import Path
import subprocess
import tempfile
import unittest


class TestT3CodeImage(unittest.TestCase):
    def setUp(self):
        self.repo_root = Path(__file__).resolve().parents[2]

    def test_t3_patch_script_contains_driver_order(self):
        from shared.image import (
            T3_DRIVER_ORDER_PATCH_TARGET,
            T3_DRIVER_ORDER_PATCH_REPLACEMENT,
            T3_PATCH_SCRIPT,
        )

        t_order = base64.b64decode(T3_DRIVER_ORDER_PATCH_TARGET).decode("utf-8")
        r_order = base64.b64decode(T3_DRIVER_ORDER_PATCH_REPLACEMENT).decode("utf-8")
        self.assertIn('"opencode"', t_order)
        self.assertIn('"antigravity"', r_order)
        self.assertIn('"kiro"', t_order)
        self.assertIn('"kiro"', r_order)
        self.assertEqual(len(t_order), 127)
        self.assertEqual(len(r_order), 127)
        self.assertLess(t_order.find('"opencode"'), t_order.find('"antigravity"'))
        self.assertLess(r_order.find('"antigravity"'), r_order.find('"opencode"'))

        self.assertIn(T3_DRIVER_ORDER_PATCH_TARGET, T3_PATCH_SCRIPT)


    def test_t3_patch_script_validity_and_execution(self):
        from shared.image import (
            T3_DRIVER_ORDER_PATCH_TARGET,
            T3_DRIVER_ORDER_PATCH_REPLACEMENT,
            T3_PATCH_SCRIPT,
            T3_SSH_PATCH_TARGET,
            T3_SSH_PATCH_REPLACEMENT,
        )

        self.assertTrue(T3_PATCH_SCRIPT.startswith("python3 -c '") and T3_PATCH_SCRIPT.endswith("'"))
        py_code = T3_PATCH_SCRIPT[len("python3 -c '") : -1]

        try:
            ast.parse(py_code)
        except SyntaxError as e:
            self.fail(f"T3_PATCH_SCRIPT contains invalid Python syntax: {e}")

        with tempfile.TemporaryDirectory() as tmpdir:
            test_bin = Path(tmpdir) / "t3"
            t1 = base64.b64decode(T3_SSH_PATCH_TARGET)
            r1 = base64.b64decode(T3_SSH_PATCH_REPLACEMENT)
            t2 = base64.b64decode(T3_DRIVER_ORDER_PATCH_TARGET)
            r2 = base64.b64decode(T3_DRIVER_ORDER_PATCH_REPLACEMENT)

            self.assertEqual(len(t1), 248)
            self.assertEqual(len(r1), 248)
            self.assertEqual(len(t2), 127)
            self.assertEqual(len(r2), 127)

            initial_content = b"PREFIX_" + t1 + b"_MIDDLE_" + t2 + b"_SUFFIX"
            test_bin.write_bytes(initial_content)

            test_cmd = T3_PATCH_SCRIPT.replace("/opt/t3/t3", str(test_bin))
            res = subprocess.run(["bash", "-c", test_cmd], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"Patch script failed: {res.stderr}")

            patched_content = test_bin.read_bytes()
            self.assertIn(r1, patched_content)
            self.assertIn(r2, patched_content)
            self.assertNotIn(t1, patched_content)
            self.assertNotIn(t2, patched_content)
            self.assertEqual(len(patched_content), len(initial_content), "Binary size must not change")

            # Verify idempotency on already-patched binary
            res_idempotent = subprocess.run(["bash", "-c", test_cmd], capture_output=True, text=True)
            self.assertEqual(res_idempotent.returncode, 0, f"Idempotent patch failed: {res_idempotent.stderr}")
            self.assertEqual(test_bin.read_bytes(), patched_content)

    def test_t3_ssh_remote_open_target_patch_exact_length(self):
        from shared.image import (
            T3_SSH_PATCH_TARGET,
            T3_SSH_PATCH_REPLACEMENT,
            T3_PATCH_SCRIPT,
        )

        t = base64.b64decode(T3_SSH_PATCH_TARGET)
        r = base64.b64decode(T3_SSH_PATCH_REPLACEMENT)
        self.assertEqual(len(t), 248)
        self.assertEqual(len(r), 248)
        self.assertEqual(len(t), len(r))
        self.assertIn("T3_SSH_HOST", r.decode("utf-8"))
        self.assertIn("SANDBOX_NAME", r.decode("utf-8"))
        self.assertIn("assert len(t1) == len(r1) == 248", T3_PATCH_SCRIPT)
