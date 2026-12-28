"""Agreement tests: the Node, SOPS, OpenCode and npm CLI pins name one artifact wherever they are installed or declared.

The Factory Backend Dockerfile repeats the Image Manifest's digests, and the host dev runner pins the SOPS digest for
its own platform. Each copy is checked against the manifest, the one authority, and each download is verified before
it is moved into place. A pinned URL or digest must match a whole command or a whole line, never a substring of one.
The environment image's commands are pinned by test_image_run_commands_golden.py, and the download registry by
test_downloads.py."""

from __future__ import annotations

import re
from pathlib import Path

from shared.image._manifest import manifest
from shared.image._versions import (
    CLAUDE_CODE_TARBALL_URL,
    CODEX_TARBALL_URL,
    NODE_SHA256,
    NODE_SIZE_BYTES,
    NODE_VERSION,
    OPENCODE_SHA512,
    OPENCODE_TARBALL_URL,
    SOPS_SHA256,
    SOPS_URL,
    VERCEL_TARBALL_URL,
)

ROOT = Path(__file__).resolve().parents[2]
BACKEND_DOCKERFILE = ROOT / "sandboxes/Dockerfile"
HOST_SOPS_MODULE = ROOT / "scripts/dev/sops.mjs"
BACKEND_BASE_HEADER = "FROM python:3.12-slim AS backend-base"
# (Dockerfile ARG, manifest versions key, tarball URL, local path) for each npm CLI the backend installs.
BACKEND_NPM_TARBALLS = (
    ("CODEX_SHA512", "codex_sha512", CODEX_TARBALL_URL, "/tmp/codex.tgz"),
    ("CLAUDE_CODE_SHA512", "claude_code_sha512", CLAUDE_CODE_TARBALL_URL, "/tmp/claude-code.tgz"),
    ("VERCEL_SHA512", "vercel_sha512", VERCEL_TARBALL_URL, "/tmp/vercel.tgz"),
)


def _backend_base_stage() -> str:
    """The Factory Backend's shared base stage, which holds the SOPS and OpenCode installs."""
    stages = re.split(r"^(?=FROM )", BACKEND_DOCKERFILE.read_text(encoding="utf-8"), flags=re.MULTILINE)
    matches = [stage for stage in stages if stage.startswith(BACKEND_BASE_HEADER + "\n")]
    assert len(matches) == 1, "expected exactly one backend-base stage"
    return matches[0]


def _commands(text: str) -> list[str]:
    """Each command of the RUN instructions in `text`, in order, exactly as written.

    A backslash at a line end continues its instruction, and `&&` separates the commands of one RUN.
    """
    joined = re.sub(r"\\\n", " ", text)
    commands: list[str] = []
    for line in joined.splitlines():
        body = line.strip()
        if not body.startswith("RUN "):
            continue
        commands.extend(part.strip() for part in body[len("RUN ") :].split(" && "))
    return commands


def _assert_commands_in_order(stage: str, expected: tuple[str, ...]) -> None:
    commands = _commands(stage)
    missing = [command for command in expected if command not in commands]
    assert not missing, missing
    positions = [commands.index(command) for command in expected]
    assert positions == sorted(positions), expected


def test_backend_image_installs_the_manifest_node_release_and_verifies_before_extracting():
    stage = _backend_base_stage()
    assert f"ARG NODE_VERSION={NODE_VERSION}" in stage.splitlines()
    assert f"ARG NODE_SHA256={NODE_SHA256}" in stage.splitlines()
    assert f"ARG NODE_SIZE_BYTES={NODE_SIZE_BYTES}" in stage.splitlines()
    _assert_commands_in_order(
        stage,
        (
            'curl -fsSL "https://nodejs.org/dist/v${NODE_VERSION}/node-v${NODE_VERSION}-linux-x64.tar.gz" -o /tmp/node.tar.gz',
            'echo "${NODE_SHA256}  /tmp/node.tar.gz" | sha256sum -c -',
            'test "$(stat -c %s /tmp/node.tar.gz)" -eq "${NODE_SIZE_BYTES}"',
            "tar -xzf /tmp/node.tar.gz -C /usr --strip-components=1 --no-same-owner "
            "--exclude='*/CHANGELOG.md' --exclude='*/LICENSE' --exclude='*/README.md'",
        ),
    )
    assert "deb.nodesource.com" not in BACKEND_DOCKERFILE.read_text(encoding="utf-8")


def test_backend_image_declares_the_manifest_sops_digest_and_verifies_before_installing():
    stage = _backend_base_stage()
    assert f"ARG SOPS_SHA256={SOPS_SHA256}" in stage.splitlines()
    _assert_commands_in_order(
        stage,
        (
            f"curl -fsSL {SOPS_URL} -o /tmp/sops",
            'echo "${SOPS_SHA256}  /tmp/sops" | sha256sum -c -',
            "install -m 0755 /tmp/sops /usr/local/bin/sops",
        ),
    )


def test_backend_image_fetches_the_manifest_opencode_package_and_verifies_before_extracting():
    stage = _backend_base_stage()
    assert f"ARG OPENCODE_SHA512={OPENCODE_SHA512}" in stage.splitlines()
    _assert_commands_in_order(
        stage,
        (
            f"curl -fsSL {OPENCODE_TARBALL_URL} -o /tmp/opencode.tgz",
            'echo "${OPENCODE_SHA512}  /tmp/opencode.tgz" | sha512sum -c -',
            "tar -xzf /tmp/opencode.tgz -C /tmp package/bin/opencode",
            "install -D -m 0755 /tmp/package/bin/opencode /root/.opencode/bin/opencode",
        ),
    )
    assert "opencode.ai/v2/install" not in BACKEND_DOCKERFILE.read_text(encoding="utf-8")


def test_backend_image_verifies_each_npm_tarball_before_installing_it():
    stage = _backend_base_stage()
    for arg, version_key, url, path in BACKEND_NPM_TARBALLS:
        digest = getattr(manifest.versions, version_key)
        assert f"ARG {arg}={digest}" in stage.splitlines()
        _assert_commands_in_order(
            stage,
            (
                f"curl -fsSL {url} -o {path}",
                f'echo "${{{arg}}}  {path}" | sha512sum -c -',
                f"npm install -g {path}",
            ),
        )


def test_host_sops_tool_pins_the_same_linux_x64_digest_as_the_images():
    match = re.search(r'"linux-x64": "([0-9a-f]{64})"', HOST_SOPS_MODULE.read_text(encoding="utf-8"))
    assert match is not None and match.group(1) == SOPS_SHA256


def test_both_images_set_opencode_disable_autoupdate():
    from shared.image._dockerfile import dockerfile

    backend_lines = [line.strip().removesuffix("\\").strip() for line in _backend_base_stage().splitlines()]
    assert "OPENCODE_DISABLE_AUTOUPDATE=1" in backend_lines
    assert "ENV OPENCODE_DISABLE_AUTOUPDATE=1" in dockerfile().splitlines()


def test_host_service_cli_tools_reuse_the_manifest_pins_and_verify_downloads():
    from sandbox.host_service._tools import HOST_CLI_TOOLS, render_install_script
    from shared.image import _versions as versions

    by_name = {tool.name: tool for tool in HOST_CLI_TOOLS}
    assert set(by_name) == {
        "node", "codex", "claude", "vercel", "sops", "opencode", "antigravity", "t3"
    }
    assert (
        by_name["node"].version,
        by_name["node"].url,
        by_name["node"].digest,
        by_name["node"].size_bytes,
    ) == (NODE_VERSION, versions.NODE_TAR_URL, NODE_SHA256, NODE_SIZE_BYTES)
    assert (by_name["sops"].url, by_name["sops"].digest) == (SOPS_URL, SOPS_SHA256)
    assert (by_name["opencode"].url, by_name["opencode"].digest) == (
        OPENCODE_TARBALL_URL, OPENCODE_SHA512
    )
    assert (
        by_name["codex"].version,
        by_name["codex"].url,
        by_name["codex"].digest,
    ) == (manifest.versions.codex_version, CODEX_TARBALL_URL, manifest.versions.codex_sha512)
    assert (
        by_name["claude"].version,
        by_name["claude"].url,
        by_name["claude"].digest,
    ) == (
        manifest.versions.claude_code_version,
        CLAUDE_CODE_TARBALL_URL,
        manifest.versions.claude_code_sha512,
    )
    assert (
        by_name["vercel"].version,
        by_name["vercel"].url,
        by_name["vercel"].digest,
    ) == (
        manifest.versions.vercel_version,
        VERCEL_TARBALL_URL,
        manifest.versions.vercel_sha512,
    )
    assert (
        by_name["antigravity"].version,
        by_name["antigravity"].url,
        by_name["antigravity"].digest,
        by_name["antigravity"].executable_bytes,
    ) == (
        versions.T3_ANTIGRAVITY_VERSION,
        versions.T3_ANTIGRAVITY_URL,
        versions.T3_ANTIGRAVITY_SHA512,
        versions.T3_ANTIGRAVITY_BYTES,
    )
    assert (by_name["t3"].version, by_name["t3"].url, by_name["t3"].digest) == (
        versions.T3_VERSION,
        versions.T3_TAR_URL,
        versions.T3_SHA256,
    )
    script = render_install_script("/opt/factory-backend/live/releases/v1.0.0-aaaaaaaaaaaa")
    for tool in HOST_CLI_TOOLS:
        assert tool.url in script and tool.digest in script
        assert script.index(tool.url) < script.index(tool.digest)
    assert "deb.nodesource.com" not in script
    assert "npx --yes" not in script
    assert "opencode.ai/v2/install" not in script
