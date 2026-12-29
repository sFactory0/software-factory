"""Golden pins of the one published environment image (ADR 0201).

The Dockerfile is generated from the Image Manifest. Its environment, apt
packages, staged files and tool-command block are pinned here so a change to
either the manifest or the generator is visible in review. Modal no longer
builds these layers itself: it pulls the digest this Dockerfile names.
"""

import unittest
from pathlib import Path

from shared.image._dockerfile import dockerfile
from shared.image._tools import BASE_TOOL_COMMANDS, TOOLS

SANDBOXES = Path(__file__).resolve().parents[2]

GOLDEN_BASE_IMAGE_ENV = {
    "DEBIAN_FRONTEND": "noninteractive",
    "UV_TOOL_DIR": "/opt/uv-tools",
    "UV_TOOL_BIN_DIR": "/usr/local/bin",
    "IS_SANDBOX": "1",
    "npm_config_manage_package_manager_versions": "false",
}

GOLDEN_BASE_IMAGE_APT_PACKAGES = (
    "curl",
    "git",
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


class TestEnvironmentImageIsUnchanged(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = dockerfile()

    def test_base_environment(self):
        for key, value in GOLDEN_BASE_IMAGE_ENV.items():
            self.assertIn(f"ENV {key}={value}", self.text)

    def test_base_apt_packages(self):
        for package in GOLDEN_BASE_IMAGE_APT_PACKAGES:
            self.assertIn(package, self.text)

    def test_base_installs_the_pinned_github_cli_release_without_apt(self):
        self.assertIn(
            "https://github.com/cli/cli/releases/download/v2.97.0/gh_2.97.0_linux_amd64.tar.gz",
            self.text,
        )
        self.assertIn(
            "a2c9b8497e1f85b1ad0dfcb78b5a622e098801b8e461e459e88e1ee12f018112",
            self.text,
        )
        self.assertIn(
            "install -D -m 0755 /tmp/gh_2.97.0_linux_amd64/bin/gh /usr/bin/gh",
            self.text,
        )
        apt_line = next(
            line for line in self.text.splitlines() if "apt-get install -y --no-install-recommends" in line
        )
        self.assertNotIn(" gh ", f" {apt_line} ")

    def test_every_tool_is_staged_at_its_manifest_path(self):
        for tool in TOOLS:
            self.assertIn(f"install -D -m", self.text)
            self.assertIn(f" {tool.install}", self.text)

    def test_tool_command_block_is_byte_identical(self):
        for command in BASE_TOOL_COMMANDS:
            self.assertIn(command.replace("/root/", "/root/"), self.text)

    def test_the_startup_script_sits_beside_its_stage_directory(self):
        self.assertIn("/tmp/factory/shared/startup.sh /root/.startup/startup.sh", self.text)
        self.assertIn("/tmp/factory/shared/startup.d/. /root/.startup/startup.d/", self.text)

    def test_the_runtime_is_staged_for_both_backends(self):
        self.assertIn("/opt/app-template", self.text)
        self.assertIn("/opt/sandboxes/sandbox", self.text)
        self.assertIn("/opt/sandboxes/shared", self.text)
        self.assertIn("software_factory.pth", self.text)
