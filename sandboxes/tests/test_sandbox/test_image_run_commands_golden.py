"""Golden pins of every base and feature `run_commands` string of the sandbox image (ADR 0148, item 5).

Each literal was copied by hand from the image module on `origin/main`, before the
package split. A later edit to one of these strings changes that layer's text, which
rebuilds every image that includes it, so the strings are pinned here, in order.
The `build_sandbox_image` strings are inline in that function, so they are pinned
by recording the calls it makes for each feature flag."""

import hashlib
import importlib
import unittest
from unittest.mock import MagicMock, patch

# The base image's install commands, in order (the `.run_commands(...)` of the base image).
GOLDEN_BASE_RUN_COMMANDS = [
    "curl -fsSL https://deb.nodesource.com/setup_24.x | bash -",
    "apt-get install -y nodejs",
    "corepack enable pnpm",
    "corepack prepare pnpm@12.25.1 --activate",
    "curl -fsSL https://github.com/getsops/sops/releases/download/v3.13.3/sops-v3.13.3.linux.amd64 -o /usr/local/bin/sops",
    "chmod +x /usr/local/bin/sops",
    "curl -fsSL https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -o /usr/local/bin/cloudflared",
    "chmod +x /usr/local/bin/cloudflared",
    "curl -fsSL https://github.com/mikefarah/yq/releases/download/v4.54.3/yq_linux_amd64 -o /usr/local/bin/yq",
    "chmod +x /usr/local/bin/yq",
    "curl -fsSL https://astral.sh/uv/install.sh | env UV_INSTALL_DIR='/usr/local/bin' sh",
    "uv tool install --no-cache --no-python-downloads --python python3 ruff==0.17.6",
    "ln -sf /usr/bin/fdfind /usr/local/bin/fd",
    "mkdir -p /opt/sf-worktree-bin && for name in python python3 python3.12 pip pip3 pytest modal-sandbox; do ln -sf /usr/local/bin/sf-worktree-venv \"/opt/sf-worktree-bin/$name\"; done",
    "mkdir -p /etc && printf '[global]\\nbreak-system-packages = true\\n' > /etc/pip.conf",
    "mkdir -p /run/sshd /root/.ssh /etc/ssh/sshd_config.d",
    "echo 'PermitRootLogin prohibit-password' > /etc/ssh/sshd_config.d/modal.conf",
    "echo 'PubkeyAuthentication yes' >> /etc/ssh/sshd_config.d/modal.conf",
    "echo 'PasswordAuthentication no' >> /etc/ssh/sshd_config.d/modal.conf",
    "ssh-keygen -A",
]

ANTIGRAVITY_DIR = (
    "/root/.t3/tools/antigravity-acp/linux-x64/versions/"
    "af3f0be58b8475940d79f9abea19e762ecc3d265ea9f56cff8dd805e27ba299b"
)

# The `run_commands` each feature flag adds, in the order build_sandbox_image applies them.
GOLDEN_FEATURE_RUN_COMMANDS = {
    "react_native": [
        "npm install -g --ignore-scripts @expo/ngrok",
        "mkdir -p /opt/android-sdk/cmdline-tools",
        "curl -fsSL https://dl.google.com/android/repository/commandlinetools-linux-11076708_latest.zip -o /tmp/cmdline-tools.zip",
        "unzip -q /tmp/cmdline-tools.zip -d /opt/android-sdk/cmdline-tools",
        "mv /opt/android-sdk/cmdline-tools/cmdline-tools /opt/android-sdk/cmdline-tools/latest",
        "rm -f /tmp/cmdline-tools.zip",
        "yes | /opt/android-sdk/cmdline-tools/latest/bin/sdkmanager --licenses > /dev/null || true",
        "/opt/android-sdk/cmdline-tools/latest/bin/sdkmanager 'platform-tools' 'platforms;android-34' 'build-tools;34.0.0' 'cmake;3.22.1' 'ndk;26.1.10909125'",
        "mkdir -p /root/.gradle /run/user/0",
    ],
    "browser": [
        "uvx playwright install --with-deps chromium",
        "chmod -R 777 /root/.cache/ms-playwright 2>/dev/null || true",
    ],
    "modal_tooling": [
        "python3 -m venv /opt/modal-env",
        "/opt/modal-env/bin/pip install --upgrade modal",
        "mkdir -p /root/.modal",
    ],
    "t3": [
        "curl -fsSL https://opencode.ai/v2/install | bash",
        # t3 implies browser tooling, so the browser pair follows the opencode install.
        "uvx playwright install --with-deps chromium",
        "chmod -R 777 /root/.cache/ms-playwright 2>/dev/null || true",
        "chmod 755 /usr/local/bin/codexprofile",
        "chmod 755 /usr/local/bin/claudeprofile",
        "npm install -g @openai/codex@0.171.0 @anthropic-ai/claude-code@2.1.332",
        "mkdir -p /opt/t3",
        "curl -fsSL https://github.com/pingdotgg/t3code/releases/download/v0.1.15/t3-0.1.15-linux-x64.tar.gz -o /tmp/t3.tar.gz",
        "echo 'ea80913cdfb6c823614cac110dc86b32dc7a9fb3369cedacea029ef08414e7a4  /tmp/t3.tar.gz' | sha256sum -c -",
        "tar -xzf /tmp/t3.tar.gz -C /opt/t3 --strip-components=1",
        "rm -f /tmp/t3.tar.gz",
        "ln -sf /opt/t3/t3 /usr/local/bin/t3",
        # T3_PATCH_SCRIPT is pinned by digest below; it lives in shared/t3_patches.py.
        "<T3_PATCH_SCRIPT>",
        f"mkdir -p {ANTIGRAVITY_DIR}",
        "curl -fsSL https://storage.googleapis.com/antigravity-public/antigravity-cli/1.5.15-5514532022517760/linux-x64/cli_linux_x64.tar.gz "
        f"| tar -xz -C {ANTIGRAVITY_DIR}",
        f"chmod 0755 {ANTIGRAVITY_DIR}/antigravity",
        f"echo '{{\"releaseId\":\"af3f0be58b8475940d79f9abea19e762ecc3d265ea9f56cff8dd805e27ba299b\",\"version\":\"1.5.15\",\"executable\":{{\"name\":\"antigravity\",\"bytes\":273879752}}}}' > {ANTIGRAVITY_DIR}/.install-complete.json",
        "echo '{\"releaseId\":\"af3f0be58b8475940d79f9abea19e762ecc3d265ea9f56cff8dd805e27ba299b\"}' > /root/.t3/tools/antigravity-acp/linux-x64/active.json",
        "/opt/t3/t3 browser setup",
    ],
    "xfce": [
        "wget -q -O /tmp/chrome.deb https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb",
        "apt-get install -y /tmp/chrome.deb && rm -f /tmp/chrome.deb",
        "sed -i 's/CLEANUP => 1/CLEANUP => 0/' /usr/share/perl5/TigerVNC/Wrapper.pm 2>/dev/null || true",
        "sed -i 's|\"$HERE/chrome\"|\"$HERE/chrome\" --no-sandbox --disable-dev-shm-usage|' /opt/google/chrome/google-chrome 2>/dev/null || true",
        "sed -i 's|Exec=/usr/bin/google-chrome-stable|Exec=/usr/bin/google-chrome-stable --no-sandbox --disable-dev-shm-usage|' /usr/share/applications/google-chrome.desktop 2>/dev/null || true",
    ],
}

T3_PATCH_SCRIPT_SHA256 = "383467e47095c616cfd8728c830df76601f8847825b3522fe5b0a1e0edce3712"


class _Recorder:
    """Stands in for a Modal Image: every method records its call and returns the recorder."""

    def __init__(self):
        self.log = []

    def __getattr__(self, name):
        def record(*args, **kwargs):
            self.log.append((name, args))
            return self

        return record

    def run_commands(self, *commands):
        return self._record("run_commands", commands)

    def _record(self, name, args):
        self.log.append((name, args))
        return self

    def run_command_strings(self):
        return [c for name, args in self.log if name == "run_commands" for c in args]


def _base_run_commands():
    base_mod = importlib.import_module("shared.image._base")
    rec = _Recorder()
    try:
        with (
            patch("modal.Image.from_registry", return_value=rec),
            patch("shared.app_staging.stage_app_template_into_image", side_effect=lambda i: i),
            patch("shared.app_staging.stage_sandbox_runtime_into_image", side_effect=lambda i: i),
        ):
            importlib.reload(base_mod)
        return [args for name, args in rec.log if name == "run_commands"]
    finally:
        importlib.reload(base_mod)


def _feature_run_commands(**flags):
    sandbox_mod = importlib.import_module("shared.image._sandbox")
    rec = _Recorder()
    with patch.object(sandbox_mod, "base_image", rec), patch.object(
        sandbox_mod, "add_local_files_if_present", side_effect=lambda img, *args, **kwargs: img
    ):
        sandbox_mod.build_sandbox_image(**flags)
    return rec.run_command_strings()


class TestBaseRunCommandsAreUnchanged(unittest.TestCase):
    def test_base_image_install_commands_match_the_pinned_text_in_order(self):
        calls = _base_run_commands()
        self.assertEqual(list(calls[0]), GOLDEN_BASE_RUN_COMMANDS)


class TestFeatureRunCommandsAreUnchanged(unittest.TestCase):
    def _assert_commands(self, commands, expected):
        if "<T3_PATCH_SCRIPT>" in expected:
            # The patch script is one long string. Check its digest, then compare the rest.
            digest_hits = [c for c in commands if hashlib.sha256(c.encode()).hexdigest() == T3_PATCH_SCRIPT_SHA256]
            self.assertEqual(len(digest_hits), 1, "the T3 patch script text changed")
            commands = [("<T3_PATCH_SCRIPT>" if c in digest_hits else c) for c in commands]
        self.assertEqual(commands, expected)

    def test_react_native_layer(self):
        self._assert_commands(_feature_run_commands(react_native=True), GOLDEN_FEATURE_RUN_COMMANDS["react_native"] + GOLDEN_FEATURE_RUN_COMMANDS["t3"])

    def test_t3_and_browser_layers_are_unconditional(self):
        self._assert_commands(_feature_run_commands(), GOLDEN_FEATURE_RUN_COMMANDS["t3"])

    def test_modal_tooling_layer(self):
        t3 = GOLDEN_FEATURE_RUN_COMMANDS["t3"]
        expected = t3[:3] + GOLDEN_FEATURE_RUN_COMMANDS["modal_tooling"] + t3[3:]
        self._assert_commands(_feature_run_commands(modal_tooling=True), expected)

    def test_xfce_layer(self):
        self._assert_commands(_feature_run_commands(xfce=True), GOLDEN_FEATURE_RUN_COMMANDS["t3"] + GOLDEN_FEATURE_RUN_COMMANDS["xfce"])


if __name__ == "__main__":
    unittest.main()
