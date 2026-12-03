"""The Shared Base Image tool table: self-validation and agreement with its copies (ADR 0148).

The table in `shared/image/_tools.py` is the one authority. `startup.sh` repeats
some of its names and symlinks on every boot, and it cannot derive them, so an
agreement test pins those copies to the table."""

import re
import unittest
from dataclasses import replace
from pathlib import Path, PurePosixPath

SANDBOXES = Path(__file__).resolve().parents[2]
STARTUP_SH = SANDBOXES / "shared" / "startup.sh"

SYMLINK_RE = re.compile(r"^ln -sf (\S+) (\S+) 2>/dev/null \|\| true$")


def _staged_bin_names(tools):
    return {PurePosixPath(t.install).name for t in tools if t.install.startswith("/usr/local/bin/")}


class TestToolRegistrySelfValidation(unittest.TestCase):
    def test_shipped_table_validates(self):
        from shared.image._tools import TOOLS, validate_tools

        validate_tools(TOOLS)

    def test_duplicate_tool_name_is_rejected(self):
        from shared.image._tools import TOOLS, validate_tools

        duplicate = (*TOOLS, replace(TOOLS[0], install="/root/other-startup.sh"))
        with self.assertRaisesRegex(ValueError, "duplicate tool name: startup"):
            validate_tools(duplicate)

    def test_duplicate_install_path_is_rejected(self):
        from shared.image._tools import TOOLS, validate_tools

        duplicate = (*TOOLS, replace(TOOLS[1], name="aliases-copy"))
        with self.assertRaisesRegex(ValueError, "duplicate install path: /root/.bash_aliases"):
            validate_tools(duplicate)

    def test_alias_colliding_with_a_staged_bin_name_is_rejected(self):
        from shared.image._tools import TOOLS, validate_tools

        ghls = next(t for t in TOOLS if t.name == "ghls")
        clash = replace(ghls, name="clash", install="/usr/local/bin/clash", bin_aliases=("ghls",))
        with self.assertRaisesRegex(ValueError, "duplicate /usr/local/bin link name: ghls"):
            validate_tools((*TOOLS, clash))

    def test_scripts_dir_tool_must_install_under_usr_local_bin(self):
        from shared.image._tools import TOOLS, validate_tools

        ghls = next(t for t in TOOLS if t.name == "ghls")
        misplaced = replace(ghls, install="/opt/ghls")
        with self.assertRaisesRegex(ValueError, "in_scripts_dir needs an install path under /usr/local/bin"):
            validate_tools((misplaced,))


class TestGeneratedCommandsAgreeWithTheTable(unittest.TestCase):
    def test_every_generated_symlink_points_at_a_staged_file(self):
        from shared.image._tools import BASE_TOOL_COMMANDS, TOOLS

        installs = {t.install for t in TOOLS}
        links = [m for c in BASE_TOOL_COMMANDS if (m := SYMLINK_RE.match(c))]
        self.assertTrue(links)
        for match in links:
            self.assertIn(match.group(1), installs)

    def test_every_chmod_path_is_a_staged_file(self):
        from shared.image._tools import BASE_TOOL_COMMANDS, TOOLS

        installs = {t.install for t in TOOLS}
        chmods = [c for c in BASE_TOOL_COMMANDS if c.startswith("chmod +x ")]
        self.assertEqual(len(chmods), 2, "one chmod group and one post-checkout hook")
        for command in chmods:
            paths = command.removeprefix("chmod +x ").split(" 2>/dev/null")[0].split()
            for path in paths:
                self.assertIn(path, installs)


class TestStartupScriptAgreesWithTheTable(unittest.TestCase):
    def setUp(self):
        self.startup = STARTUP_SH.read_text(encoding="utf-8")

    def test_startup_relinks_are_generated_base_symlinks(self):
        from shared.image._tools import BASE_TOOL_COMMANDS, TOOLS

        generated = set(BASE_TOOL_COMMANDS)
        staged = _staged_bin_names(TOOLS)
        checked = 0
        for line in self.startup.splitlines():
            match = SYMLINK_RE.match(line)
            if not match or PurePosixPath(match.group(1)).name not in staged:
                continue
            checked += 1
            self.assertIn(line, generated, f"startup.sh relinks what the table does not generate: {line}")
        self.assertGreater(checked, 0)

    def test_startup_loops_name_only_staged_tools(self):
        from shared.image._tools import TOOLS

        staged = _staged_bin_names(TOOLS)
        loops = re.findall(r"^\s*for cmd in ([^;]+); do", self.startup, flags=re.MULTILINE)
        self.assertTrue(loops)
        for names in loops:
            for name in names.split():
                self.assertIn(name, staged, f"startup.sh loops over an unstaged tool: {name}")


if __name__ == "__main__":
    unittest.main()
