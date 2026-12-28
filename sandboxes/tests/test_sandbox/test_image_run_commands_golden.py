"""Golden pins of the generated environment Dockerfile and Modal's optional layers (ADR 0201).

The base and unconditional layers moved into the published image; their command
text is pinned here against the generated Dockerfile. `build_sandbox_image`
adds only Modal's adapter command and the optional capability layers, whose
command text is pinned by recording the calls it makes.
"""

import hashlib
import importlib
import re
import xml.etree.ElementTree as ET
from unittest.mock import patch

from shared.image._dockerfile import dockerfile

ANTIGRAVITY_DIR = (
    "/root/.t3/tools/antigravity-acp/linux-x64/versions/"
    "c1a8daa2fba8a7e03d2281c524bf48ff8f76d83d8f91b8dda24d9638b913eed3"
)

# The base image's install commands, in order, as the Dockerfile renders them.
GOLDEN_BASE_RUN_COMMANDS = [
    "curl -fsSL https://nodejs.org/dist/v24.24.0/node-v24.24.0-linux-x64.tar.gz -o /tmp/node.tar.gz",
    "echo 'dde10a3a9dc4b3a942ecd0aef322dd9ed3ad869eebe7988cfba8101efd6ea937  /tmp/node.tar.gz' | sha256sum -c -",
    'test "$(stat -c %s /tmp/node.tar.gz)" -eq 58536341',
    "tar -xzf /tmp/node.tar.gz -C /usr --strip-components=1 --no-same-owner --exclude='*/CHANGELOG.md' --exclude='*/LICENSE' --exclude='*/README.md'",
    "rm -f /tmp/node.tar.gz",
    "curl -fsSL https://registry.npmjs.org/pnpm/-/pnpm-12.25.1.tgz -o /tmp/pnpm.tgz",
    "echo 'a6c677d7034d3d79af136f33db33cd6d4133d73fa565a06bd64a8f096d2537dd87a08d68e18ff377771ff51c18e2ec31be03b44670eb19e241890eae3aed016a  /tmp/pnpm.tgz' | sha512sum -c -",
    "npm install -g /tmp/pnpm.tgz",
    "rm -f /tmp/pnpm.tgz",
    "curl -fsSL https://github.com/getsops/sops/releases/download/v3.13.3/sops-v3.13.3.linux.amd64 -o /tmp/sops",
    "echo 'e5bec3346a873ae91d871550f3e698c1aad962aff462a080e40f25fde17fef6b  /tmp/sops' | sha256sum -c -",
    "install -m 0755 /tmp/sops /usr/local/bin/sops",
    "rm -f /tmp/sops",
    "curl -fsSL https://github.com/cloudflare/cloudflared/releases/download/2026.12.2/cloudflared-linux-amd64 -o /usr/local/bin/cloudflared",
    "echo '758796d8fdea3c095a6899865e50a7a80b99d12d63a6e0e881ac14dcb1da51c2  /usr/local/bin/cloudflared' | sha256sum -c -",
    "chmod +x /usr/local/bin/cloudflared",
    "curl -fsSL https://github.com/mikefarah/yq/releases/download/v4.54.3/yq_linux_amd64 -o /usr/local/bin/yq",
    "echo '129534601871538efe0ba4c5e62a34fb1d5f469bcb975c4fddeb467d82974973  /usr/local/bin/yq' | sha256sum -c -",
    "chmod +x /usr/local/bin/yq",
    "curl -fsSL https://github.com/cli/cli/releases/download/v2.97.0/gh_2.97.0_linux_amd64.tar.gz -o /tmp/gh_2.97.0_linux_amd64.tar.gz",
    "echo 'a2c9b8497e1f85b1ad0dfcb78b5a622e098801b8e461e459e88e1ee12f018112  /tmp/gh_2.97.0_linux_amd64.tar.gz' | sha256sum -c -",
    "tar -xzf /tmp/gh_2.97.0_linux_amd64.tar.gz -C /tmp",
    "install -D -m 0755 /tmp/gh_2.97.0_linux_amd64/bin/gh /usr/bin/gh",
    "rm -rf /tmp/gh_2.97.0_linux_amd64 /tmp/gh_2.97.0_linux_amd64.tar.gz",
    "curl -fsSL https://github.com/astral-sh/uv/releases/download/0.14.0/uv-x86_64-unknown-linux-gnu.tar.gz -o /tmp/uv.tar.gz",
    "echo '5ef099434875a9c9178db4c6d058b829f9b0619aaf9258ee38dec848acc216b9  /tmp/uv.tar.gz' | sha256sum -c -",
    "tar -xzf /tmp/uv.tar.gz -C /tmp",
    "install -m 0755 /tmp/uv-x86_64-unknown-linux-gnu/uv /tmp/uv-x86_64-unknown-linux-gnu/uvx /usr/local/bin/",
    "rm -rf /tmp/uv.tar.gz /tmp/uv-x86_64-unknown-linux-gnu",
    "curl -fsSL https://files.pythonhosted.org/packages/be/48/3df7d81249fd69ee6a49519b149fb5d11e13118fd7d0e8d65329a237087b/ruff-0.17.6-py3-none-manylinux_2_17_x86_64.manylinux2014_x86_64.whl -o /tmp/ruff-0.17.6-py3-none-manylinux_2_17_x86_64.manylinux2014_x86_64.whl",
    "echo 'aa3b08254a732acba246891089a152c47c5733dc36b8ecb76ce8602f8326e5e4  /tmp/ruff-0.17.6-py3-none-manylinux_2_17_x86_64.manylinux2014_x86_64.whl' | sha256sum -c -",
    "uv tool install --no-cache --no-python-downloads --python python3 /tmp/ruff-0.17.6-py3-none-manylinux_2_17_x86_64.manylinux2014_x86_64.whl",
    "rm -f /tmp/ruff-0.17.6-py3-none-manylinux_2_17_x86_64.manylinux2014_x86_64.whl",
    "ln -sf /usr/bin/fdfind /usr/local/bin/fd",
    "mkdir -p /opt/sf-worktree-bin && for name in python python3 python3.12 pip pip3 pytest modal-sandbox; do ln -sf /usr/local/bin/sf-worktree-venv \"/opt/sf-worktree-bin/$name\"; done",
    "mkdir -p /etc && printf '[global]\\nbreak-system-packages = true\\n' > /etc/pip.conf",
    "mkdir -p /run/sshd /root/.ssh /etc/ssh/sshd_config.d",
    "echo 'PermitRootLogin prohibit-password' > /etc/ssh/sshd_config.d/modal.conf",
    "echo 'PubkeyAuthentication yes' >> /etc/ssh/sshd_config.d/modal.conf",
    "echo 'PasswordAuthentication no' >> /etc/ssh/sshd_config.d/modal.conf",
    "ssh-keygen -A",
]

# The t3_opencode layer, in order: the npm tarball is verified by sha512 before its binary is extracted.
GOLDEN_OPENCODE_RUN_COMMANDS = [
    "curl -fsSL https://registry.npmjs.org/@opencode/cli-linux-x64/-/cli-linux-x64-2.6.7.tgz -o /tmp/opencode.tgz",
    "echo 'e297e99b4aa662eac53d625edf47affe1c3a053b9bd2681d2e4060aae913b10c703a1fc3205d1eac9b01d2649b4fa5523094bc8bf6721e530e41502f49f6ef44  /tmp/opencode.tgz' | sha512sum -c -",
    "tar -xzf /tmp/opencode.tgz -C /tmp package/bin/opencode",
    "install -D -m 0755 /tmp/package/bin/opencode /root/.opencode/bin/opencode",
    "rm -rf /tmp/opencode.tgz /tmp/package",
]

GOLDEN_OPTIONAL_RUN_COMMANDS = {
    "react_native": [
        "curl -fsSL https://registry.npmjs.org/@expo/ngrok/-/ngrok-4.1.3.tgz -o /tmp/ngrok.tgz",
        "echo '004498691386206296c16994c90a145dc6ef6946639a979c0b96ee02b5f1628bbe4480fcd7717c4f46398d0d87518e3d999a587c98b2f68878552377ec682b5c  /tmp/ngrok.tgz' | sha512sum -c -",
        "npm install -g --ignore-scripts /tmp/ngrok.tgz",
        "rm -f /tmp/ngrok.tgz",
        "mkdir -p /opt/android-sdk/cmdline-tools",
        "curl -fsSL https://dl.google.com/android/repository/commandlinetools-linux-11076708_latest.zip -o /tmp/cmdline-tools.zip",
        "echo 'd313adb7aedccf6cf0cfca51ec180f0059f5f8f8  /tmp/cmdline-tools.zip' | sha1sum -c -",
        "test \"$(stat -c %s /tmp/cmdline-tools.zip)\" -eq 153607504",
        "unzip -q /tmp/cmdline-tools.zip -d /opt/android-sdk/cmdline-tools",
        "mv /opt/android-sdk/cmdline-tools/cmdline-tools /opt/android-sdk/cmdline-tools/latest",
        "rm -f /tmp/cmdline-tools.zip",
        "yes | /opt/android-sdk/cmdline-tools/latest/bin/sdkmanager --licenses > /dev/null || true",
        "curl -fsSL https://dl.google.com/android/repository/platform-tools_r37.0.4-linux.zip -o /tmp/platform-tools.zip",
        "echo 'ea47cb02c83c6194957d618fe62c3d68bccd7f38  /tmp/platform-tools.zip' | sha1sum -c -",
        "test \"$(stat -c %s /tmp/platform-tools.zip)\" -eq 9562182",
        "unzip -q /tmp/platform-tools.zip -d /opt/android-sdk",
        "rm -f /tmp/platform-tools.zip",
        "curl -fsSL https://dl.google.com/android/repository/platform-34-ext7_r03.zip -o /tmp/platform-34.zip",
        "echo '1f2e9478d6a7601425ceaa553311dc43191f103d  /tmp/platform-34.zip' | sha1sum -c -",
        "test \"$(stat -c %s /tmp/platform-34.zip)\" -eq 63180081",
        "unzip -q /tmp/platform-34.zip -d /opt/android-sdk/platforms",
        "rm -f /tmp/platform-34.zip",
        "curl -fsSL https://dl.google.com/android/repository/build-tools_r34-linux.zip -o /tmp/build-tools-34.zip",
        "echo 'd6d58e0c6925a9e4d9a541e84cd1f405c2f9d2a9  /tmp/build-tools-34.zip' | sha1sum -c -",
        "test \"$(stat -c %s /tmp/build-tools-34.zip)\" -eq 61224257",
        "unzip -q /tmp/build-tools-34.zip -d /opt/android-sdk/build-tools",
        "mv /opt/android-sdk/build-tools/android-14 /opt/android-sdk/build-tools/34.0.0",
        "rm -f /tmp/build-tools-34.zip",
        "mkdir -p /opt/android-sdk/cmake/3.22.1",
        "curl -fsSL https://dl.google.com/android/repository/cmake-3.22.1-linux.zip -o /tmp/cmake.zip",
        "echo 'fd0a48b4a758310df8c7aa51f59840ed48fe7ed8  /tmp/cmake.zip' | sha1sum -c -",
        'test "$(stat -c %s /tmp/cmake.zip)" -eq 22308647',
        "unzip -q /tmp/cmake.zip -d /opt/android-sdk/cmake/3.22.1",
        "printf '%s\\n' '<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>' '<ns2:repository xmlns:ns2=\"http://schemas.android.com/repository/android/common/02\" xmlns:ns5=\"http://schemas.android.com/repository/android/generic/02\"><localPackage path=\"cmake;3.22.1\" obsolete=\"false\"><type-details xmlns:xsi=\"http://www.w3.org/2001/XMLSchema-instance\" xsi:type=\"ns5:genericDetailsType\"/><revision><major>3</major><minor>22</minor><micro>1</micro></revision><display-name>CMake 3.22.1</display-name></localPackage></ns2:repository>' > /opt/android-sdk/cmake/3.22.1/package.xml",
        "rm -f /tmp/cmake.zip",
        "mkdir -p /opt/android-sdk/ndk",
        "curl -fsSL https://dl.google.com/android/repository/android-ndk-r26b-linux.zip -o /tmp/ndk.zip",
        "echo 'fdf33d9f6c1b3f16e5459d53a82c7d2201edbcc4  /tmp/ndk.zip' | sha1sum -c -",
        'test "$(stat -c %s /tmp/ndk.zip)" -eq 669320864',
        "unzip -q /tmp/ndk.zip -d /opt/android-sdk/ndk",
        "mv /opt/android-sdk/ndk/android-ndk-r26b /opt/android-sdk/ndk/26.1.10909125",
        "printf '%s\\n' '<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>' '<ns2:repository xmlns:ns2=\"http://schemas.android.com/repository/android/common/02\" xmlns:ns5=\"http://schemas.android.com/repository/android/generic/02\"><localPackage path=\"ndk;26.1.10909125\" obsolete=\"false\"><type-details xmlns:xsi=\"http://www.w3.org/2001/XMLSchema-instance\" xsi:type=\"ns5:genericDetailsType\"/><revision><major>26</major><minor>1</minor><micro>10909125</micro></revision><display-name>NDK (Side by side) 26.1.10909125</display-name></localPackage></ns2:repository>' > /opt/android-sdk/ndk/26.1.10909125/package.xml",
        "rm -f /tmp/ndk.zip",
        "mkdir -p /root/.gradle /run/user/0",
    ],
    "modal_tooling": [
        "python3 -m venv /opt/modal-env",
        "curl -fsSL https://files.pythonhosted.org/packages/5a/fe/bcc411ecde2ce9bc21e313a30fbc6961ae74e5b72f098c9df771997933a1/modal-1.7.1-py3-none-any.whl -o /tmp/modal-1.7.1-py3-none-any.whl",
        "echo '12e5827e87753722bae8bd8aa21f07ca1e39cadc07e06c37cf18baadf8ee2fc6  /tmp/modal-1.7.1-py3-none-any.whl' | sha256sum -c -",
        "/opt/modal-env/bin/pip install /tmp/modal-1.7.1-py3-none-any.whl",
        "rm -f /tmp/modal-1.7.1-py3-none-any.whl",
        "mkdir -p /root/.modal",
    ],
    "xfce": [
        "curl -fsSL https://dl.google.com/linux/chrome/deb/pool/main/g/google-chrome-stable/google-chrome-stable_159.0.8154.112-1_amd64.deb -o /tmp/chrome.deb",
        "echo '41145cd1d7b45a1e6138cb5dd57af3ceadd500693c011638c9befc8be8cede84  /tmp/chrome.deb' | sha256sum -c -",
        'test "$(stat -c %s /tmp/chrome.deb)" -eq 151773312',
        "apt-get install -y /tmp/chrome.deb && rm -f /tmp/chrome.deb",
        "sed -i 's/CLEANUP => 1/CLEANUP => 0/' /usr/share/perl5/TigerVNC/Wrapper.pm 2>/dev/null || true",
        "sed -i 's|\"$HERE/chrome\"|\"$HERE/chrome\" --no-sandbox --disable-dev-shm-usage|' /opt/google/chrome/google-chrome 2>/dev/null || true",
        "sed -i 's|Exec=/usr/bin/google-chrome-stable|Exec=/usr/bin/google-chrome-stable --no-sandbox --disable-dev-shm-usage|' /usr/share/applications/google-chrome.desktop 2>/dev/null || true",
    ],
}

T3_PATCH_SCRIPT_SHA256 = "383467e47095c616cfd8728c830df76601f8847825b3522fe5b0a1e0edce3712"


class _Recorder:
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


def _feature_run_commands(**flags):
    sandbox_mod = importlib.import_module("shared.image._sandbox")
    rec = _Recorder()
    with patch.object(sandbox_mod, "environment_image", lambda **kwargs: rec), patch.object(
        sandbox_mod, "add_local_files_if_present", side_effect=lambda img, *args, **kwargs: img
    ):
        sandbox_mod.build_sandbox_image(environment_ref="ghcr.io/example/environment@sha256:" + "a" * 64, **flags)
    return rec.run_command_strings()


class TestEnvironmentDockerfileCommandsAreUnchanged:
    def test_base_install_commands_match_the_pinned_text_in_order(self):
        text = dockerfile()
        positions = [text.find(command) for command in GOLDEN_BASE_RUN_COMMANDS]
        assert all(position >= 0 for position in positions), positions
        assert positions == sorted(positions)

    def test_the_opencode_layer_verifies_the_npm_package_before_extracting_it(self):
        text = dockerfile()
        positions = [text.find(command) for command in GOLDEN_OPENCODE_RUN_COMMANDS]
        assert all(position >= 0 for position in positions), positions
        assert positions == sorted(positions)
        assert "https://opencode.ai/v2/install" not in text

    def test_the_t3_runtime_commands_are_in_the_image(self):
        text = dockerfile()
        for command in (
            "npm install -g /tmp/codex.tgz",
            "npm install -g /tmp/claude-code.tgz",
            "curl -fsSL https://github.com/pingdotgg/t3code/releases/download/v0.1.15/t3-0.1.15-linux-x64.tar.gz -o /tmp/t3.tar.gz",
            f"mkdir -p {ANTIGRAVITY_DIR}",
            f"echo '{{\"releaseId\":\"c1a8daa2fba8a7e03d2281c524bf48ff8f76d83d8f91b8dda24d9638b913eed3\",\"version\":\"1.5.29\",\"executable\":{{\"name\":\"antigravity\",\"bytes\":338625512}}}}' > {ANTIGRAVITY_DIR}/.install-complete.json",
        ):
            assert command in text
        from shared.t3_patches import T3_PATCH_SCRIPT

        assert hashlib.sha256(T3_PATCH_SCRIPT.encode()).hexdigest() == T3_PATCH_SCRIPT_SHA256
        assert T3_PATCH_SCRIPT in text
        assert "/opt/t3/t3 browser setup" not in text


class TestModalOptionalLayersAreUnchanged:
    def _assert_commands(self, commands, expected):
        assert commands == expected

    def test_the_modal_adapter_runs_the_t3_browser_setup(self):
        assert _feature_run_commands() == ["/opt/t3/t3 browser setup"]

    def test_react_native_layer(self):
        self._assert_commands(
            _feature_run_commands(react_native=True),
            ["/opt/t3/t3 browser setup", *GOLDEN_OPTIONAL_RUN_COMMANDS["react_native"]],
        )

    def test_modal_tooling_layer(self):
        self._assert_commands(
            _feature_run_commands(modal_tooling=True),
            ["/opt/t3/t3 browser setup", *GOLDEN_OPTIONAL_RUN_COMMANDS["modal_tooling"]],
        )

    def test_xfce_layer(self):
        self._assert_commands(
            _feature_run_commands(xfce=True),
            ["/opt/t3/t3 browser setup", *GOLDEN_OPTIONAL_RUN_COMMANDS["xfce"]],
        )


def test_android_cmake_and_ndk_write_valid_sdk_package_metadata():
    commands = _feature_run_commands(react_native=True)
    xml_commands = [command for command in commands if command.endswith("/package.xml")]
    assert len(xml_commands) == 2
    packages = {}
    for command in xml_commands:
        match = re.search(r"'(<ns2:repository .*?</ns2:repository>)'", command)
        assert match is not None
        root = ET.fromstring(match.group(1))
        local = next(element for element in root if element.tag.endswith("localPackage"))
        packages[local.attrib["path"]] = local
    for path, major, minor, micro in (
        ("cmake;3.22.1", "3", "22", "1"),
        ("ndk;26.1.10909125", "26", "1", "10909125"),
    ):
        local = packages[path]
        assert local.attrib["obsolete"] == "false"
        revision = next(element for element in local if element.tag.endswith("revision"))
        assert [revision.findtext(tag) for tag in ("major", "minor", "micro")] == [major, minor, micro]
        display = next(element for element in local if element.tag.endswith("display-name"))
        assert display.text and path.split(";", 1)[1] in display.text
    assert not any("sdkmanager '" in command for command in commands)
