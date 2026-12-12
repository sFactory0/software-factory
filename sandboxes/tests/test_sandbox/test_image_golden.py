"""Golden pins of the Shared Base Image layers (ADR 0148, item 5).

Modal caches each image layer by its command text and order, so changing any
literal below rebuilds every sandbox image. The literals were copied from
`sandboxes/shared/image.py` before that module became a package, and the
refactor must reproduce them byte for byte. Local paths are pinned relative to
`sandboxes/` so the test is portable.
"""

import importlib
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

SANDBOXES = Path(__file__).resolve().parents[2]

GOLDEN_BASE_IMAGE_FILES = [
    ("shared/startup.sh", "/root/.startup/startup.sh"),
    ("shared/aliases.bash", "/root/.bash_aliases"),
    ("shared/gitconfig", "/root/.gitconfig"),
    ("scripts/setup.sh", "/root/.scripts/setup.sh"),
    ("scripts/ghls", "/usr/local/bin/ghls"),
    ("scripts/ghpr", "/usr/local/bin/ghpr"),
    ("scripts/ghclone", "/usr/local/bin/ghclone"),
    ("scripts/push_repo_env.py", "/usr/local/bin/push-repo-env"),
    ("scripts/pull_repo_env.py", "/usr/local/bin/pull-repo-env"),
    ("scripts/local_dev_login.py", "/usr/local/bin/local-dev-login"),
    ("scripts/create_db.py", "/usr/local/bin/create-db"),
    ("scripts/create_s3.py", "/usr/local/bin/create-s3"),
    ("scripts/create_app.py", "/usr/local/bin/create-app"),
    ("shared/t3_usage_sync.py", "/usr/local/bin/t3-usage-sync"),
    ("shared/t3_usage_layout.py", "/usr/local/bin/t3_usage_layout.py"),
    ("shared/t3_usage_layout_strict.py", "/usr/local/bin/t3_usage_layout_strict.py"),
    ("shared/t3_usage_slim.py", "/usr/local/bin/t3_usage_slim.py"),
    ("shared/t3_usage_roots.py", "/usr/local/bin/t3_usage_roots.py"),
    ("shared/writing_model.py", "/usr/local/lib/factory/writing_model.py"),
    ("shared/git-hooks/post-checkout", "/root/.git-hooks/post-checkout"),
    ("shared/desktop-service", "/usr/local/bin/desktop-service"),
    ("shared/repo_bootstrap.py", "/usr/local/bin/repo-bootstrap"),
    ("shared/worktree_venv.py", "/usr/local/bin/sf-worktree-venv"),
    ("shared/sandbox_context.py", "/usr/local/bin/check-software-factory"),
    ("shared/sandbox_context_format.py", "/usr/local/bin/sandbox_context_format.py"),
]

GOLDEN_BASE_IMAGE_ENV = {
    "DEBIAN_FRONTEND": "noninteractive",
    "UV_TOOL_DIR": "/opt/uv-tools",
    "UV_TOOL_BIN_DIR": "/usr/local/bin",
    "IS_SANDBOX": "1",
}

GOLDEN_BASE_IMAGE_APT_PACKAGES = (
    "curl",
    "git",
    "gh",
    "htop",
    "jq",
    "openssh-server",
    "wget",
    "docker.io",
    "docker-buildx",
    "docker-compose-v2",
    "unzip",
    "ripgrep",
    "age",
    "tree",
    "lsof",
    "psmisc",
    "fd-find",
    "python3",
    "python3-pip",
    "python3-venv",
    "python-is-python3",
    "file",
    "bsdextrautils",
    "bc",
    "gettext-base",
    "xxd",
    "dos2unix",
    "zip",
    "zstd",
    "dnsutils",
    "iputils-ping",
    "rsync",
    "socat",
    "strace",
    "postgresql-client",
    "sqlite3",
    "shfmt",
    "shellcheck",
    "tmux",
    "nano",
    "libnss3",
    "libatk1.0-0t64",
    "libatk-bridge2.0-0t64",
    "libatspi2.0-0t64",
    "libdbus-1-3",
    "libx11-6",
    "libxcb1",
    "libxcomposite1",
    "libxdamage1",
    "libxext6",
    "libxfixes3",
    "libxrandr2",
    "libxkbcommon0",
    "libgbm1",
    "libatomic1",
    "libasound2t64",
    "libexpat1",
    "fontconfig",
    "fonts-liberation",
)

# The single `run_commands` block that chmods the staged tools, links their
# aliases, and marks the post-checkout hook executable. Order is significant.
GOLDEN_TOOL_COMMANDS = [
    "chmod +x /usr/local/bin/ghls /usr/local/bin/ghpr /usr/local/bin/ghclone /usr/local/bin/push-repo-env /usr/local/bin/pull-repo-env /usr/local/bin/local-dev-login /usr/local/bin/create-db /usr/local/bin/create-s3 /usr/local/bin/create-app /usr/local/bin/t3-usage-sync /usr/local/bin/desktop-service /usr/local/bin/repo-bootstrap /usr/local/bin/sf-worktree-venv /usr/local/bin/check-software-factory /root/.scripts/setup.sh 2>/dev/null || true",
    "ln -sf /usr/local/bin/push-repo-env /usr/local/bin/push_repo_env.py 2>/dev/null || true",
    "ln -sf /usr/local/bin/pull-repo-env /usr/local/bin/pull_repo_env.py 2>/dev/null || true",
    "ln -sf /usr/local/bin/local-dev-login /usr/local/bin/local_dev_login.py 2>/dev/null || true",
    "ln -sf /usr/local/bin/create-db /usr/local/bin/create_db.py 2>/dev/null || true",
    "ln -sf /usr/local/bin/create-s3 /usr/local/bin/create_s3.py 2>/dev/null || true",
    "ln -sf /usr/local/bin/create-app /usr/local/bin/create_app.py 2>/dev/null || true",
    "ln -sf /usr/local/bin/t3-usage-sync /usr/local/bin/t3_usage_sync 2>/dev/null || true",
    "ln -sf /usr/local/bin/check-software-factory /usr/local/bin/check-sf 2>/dev/null || true",
    "mkdir -p /root/.scripts",
    "ln -sf /usr/local/bin/ghls /root/.scripts/ghls 2>/dev/null || true",
    "ln -sf /usr/local/bin/ghpr /root/.scripts/ghpr 2>/dev/null || true",
    "ln -sf /usr/local/bin/ghclone /root/.scripts/ghclone 2>/dev/null || true",
    "ln -sf /usr/local/bin/push-repo-env /root/.scripts/push-repo-env 2>/dev/null || true",
    "ln -sf /usr/local/bin/pull-repo-env /root/.scripts/pull-repo-env 2>/dev/null || true",
    "ln -sf /usr/local/bin/local-dev-login /root/.scripts/local-dev-login 2>/dev/null || true",
    "ln -sf /usr/local/bin/create-db /root/.scripts/create-db 2>/dev/null || true",
    "ln -sf /usr/local/bin/create-s3 /root/.scripts/create-s3 2>/dev/null || true",
    "ln -sf /usr/local/bin/create-app /root/.scripts/create-app 2>/dev/null || true",
    "ln -sf /usr/local/bin/t3-usage-sync /root/.scripts/t3-usage-sync 2>/dev/null || true",
    "chmod +x /root/.git-hooks/post-checkout 2>/dev/null || true",
]


def _record_base_image_layers():
    """Builds the base image with a recording Image and returns the layer calls.

    The Modal Image is opaque, so the test records the calls the module makes
    on it: the env, the apt packages, the staged files and the commands."""
    base_mod = importlib.import_module("shared.image._base")

    mock_image = MagicMock()
    for method in ("env", "apt_install", "run_commands", "add_local_file", "add_local_dir"):
        getattr(mock_image, method).return_value = mock_image

    try:
        with (
            patch("modal.Image.from_registry", return_value=mock_image) as from_registry,
            patch("shared.app_staging.stage_app_template_into_image", side_effect=lambda img: img),
            patch("shared.app_staging.stage_sandbox_runtime_into_image", side_effect=lambda img: img),
        ):
            importlib.reload(base_mod)
            return {
                "from_registry": from_registry.call_args_list,
                "env": mock_image.env.call_args_list,
                "apt_install": mock_image.apt_install.call_args_list,
                "add_local_file": mock_image.add_local_file.call_args_list,
                "run_commands": [call.args for call in mock_image.run_commands.call_args_list],
            }
    finally:
        importlib.reload(base_mod)


class TestBaseImageLayersAreUnchanged(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.layers = _record_base_image_layers()

    def test_base_image_source_and_registry(self):
        self.assertEqual(
            [c.args for c in self.layers["from_registry"]],
            [("ubuntu:24.04",)],
        )
        self.assertEqual(
            [c.kwargs for c in self.layers["from_registry"]],
            [{"add_python": "3.12"}],
        )

    def test_base_image_env_and_apt_packages(self):
        self.assertEqual(
            [c.args for c in self.layers["env"]],
            [(GOLDEN_BASE_IMAGE_ENV,)],
        )
        self.assertEqual(
            [c.args for c in self.layers["apt_install"]],
            [GOLDEN_BASE_IMAGE_APT_PACKAGES],
        )

    def test_staged_base_files_in_order(self):
        staged = [
            (
                Path(call.args[0]).resolve().relative_to(SANDBOXES).as_posix(),
                call.args[1],
            )
            for call in self.layers["add_local_file"]
        ]
        # The skills directory is staged with add_local_dir, not add_local_file.
        self.assertEqual(staged, GOLDEN_BASE_IMAGE_FILES)

    def test_tool_command_block_is_byte_identical(self):
        blocks = [args for args in self.layers["run_commands"] if GOLDEN_TOOL_COMMANDS[0] in args]
        self.assertEqual(len(blocks), 1, "exactly one run_commands call carries the tool block")
        commands = blocks[0]
        start = commands.index(GOLDEN_TOOL_COMMANDS[0])
        self.assertEqual(list(commands[start:start + len(GOLDEN_TOOL_COMMANDS)]), GOLDEN_TOOL_COMMANDS)
        self.assertEqual(
            start + len(GOLDEN_TOOL_COMMANDS),
            len(commands),
            "the tool block ends the base run_commands call",
        )
