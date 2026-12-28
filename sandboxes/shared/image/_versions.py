"""Pinned versions of the tools baked into sandbox images.

The pins live once, in `manifest.yaml`. This module exposes them under their
historical names and computes the URLs and JSON blobs that are derived from
them. An agreement test checks the other places that name a version.
"""

from ._manifest import manifest

_VERSIONS = manifest.versions

RUFF_VERSION = _VERSIONS.ruff
NODE_MAJOR = _VERSIONS.node_major
NODE_VERSION = _VERSIONS.node_version
NODE_SHA256 = _VERSIONS.node_sha256
NODE_SIZE_BYTES = _VERSIONS.node_size_bytes
NODE_TAR_URL = (
    f"https://nodejs.org/dist/v{NODE_VERSION}/node-v{NODE_VERSION}-linux-x64.tar.gz"
)
PNPM_VERSION = _VERSIONS.pnpm
PYTHON_VERSION = manifest.base.image.python
SOPS_VERSION = _VERSIONS.sops
SOPS_SHA256 = _VERSIONS.sops_sha256
SOPS_URL = (
    f"https://github.com/getsops/sops/releases/download/{SOPS_VERSION}/"
    f"sops-{SOPS_VERSION}.linux.amd64"
)
YQ_VERSION = _VERSIONS.yq

# GitHub CLI official release
GH_VERSION = _VERSIONS.gh_version
GH_SHA256 = _VERSIONS.gh_sha256
GH_TAR_URL = (
    f"https://github.com/cli/cli/releases/download/v{GH_VERSION}/"
    f"gh_{GH_VERSION}_linux_amd64.tar.gz"
)


def _npm_tarball_url(package: str, version: str) -> str:
    """The registry tarball of one npm package version, e.g. `@openai/codex` 0.171.0."""
    name = package.rsplit("/", 1)[-1]
    return f"https://registry.npmjs.org/{package}/-/{name}-{version}.tgz"


# npm CLIs installed from their verified registry tarballs (ADR 0039)
CODEX_TARBALL_URL = _npm_tarball_url("@openai/codex", _VERSIONS.codex_version)
CLAUDE_CODE_TARBALL_URL = _npm_tarball_url("@anthropic-ai/claude-code", _VERSIONS.claude_code_version)
NGROK_TARBALL_URL = _npm_tarball_url("@expo/ngrok", _VERSIONS.ngrok_version)
VERCEL_TARBALL_URL = _npm_tarball_url("vercel", _VERSIONS.vercel_version)
PNPM_TARBALL_URL = _npm_tarball_url("pnpm", _VERSIONS.pnpm)

# Google Chrome stable .deb pinned from Google's signed apt repository Packages index (ADR 0070).
CHROME_VERSION = _VERSIONS.chrome_version
CHROME_SHA256 = _VERSIONS.chrome_sha256
CHROME_DEB_URL = (
    "https://dl.google.com/linux/chrome/deb/pool/main/g/google-chrome-stable/"
    f"google-chrome-stable_{CHROME_VERSION}_amd64.deb"
)

# Android SDK packages whose archives Google's repository index publishes with SHA-1 digests (ADR 0039).
ANDROID_CMAKE_VERSION = _VERSIONS.android_cmake_version
ANDROID_CMAKE_SHA1 = _VERSIONS.android_cmake_sha1
ANDROID_CMAKE_URL = (
    "https://dl.google.com/android/repository/"
    f"cmake-{ANDROID_CMAKE_VERSION}-linux.zip"
)
ANDROID_NDK_VERSION = _VERSIONS.android_ndk_version
ANDROID_NDK_SHA1 = _VERSIONS.android_ndk_sha1
ANDROID_NDK_URL = "https://dl.google.com/android/repository/android-ndk-r26b-linux.zip"

# T3 Code release and the Codex and Claude Code CLIs it drives
T3_VERSION = _VERSIONS.t3_version
T3_SHA256 = _VERSIONS.t3_sha256
CODEX_VERSION = _VERSIONS.codex_version
CLAUDE_CODE_VERSION = _VERSIONS.claude_code_version
# OpenCode CLI: the npm package the official installer downloads, pinned to the version it resolves
OPENCODE_VERSION = _VERSIONS.opencode_version
OPENCODE_SHA512 = _VERSIONS.opencode_sha512
OPENCODE_TARBALL_URL = (
    f"https://registry.npmjs.org/@opencode/cli-linux-x64/-/cli-linux-x64-{OPENCODE_VERSION}.tgz"
)
T3_TAR_URL = (
    f"https://github.com/pingdotgg/t3code/releases/download/v{T3_VERSION}/"
    f"t3-{T3_VERSION}-linux-x64.tar.gz"
)

# Antigravity ACP runtime
T3_ANTIGRAVITY_VERSION = _VERSIONS.antigravity_version
T3_ANTIGRAVITY_SHA512 = _VERSIONS.antigravity_sha512
T3_ANTIGRAVITY_RELEASE_ID = T3_ANTIGRAVITY_SHA512[:64]
T3_ANTIGRAVITY_URL = (
    f"https://storage.googleapis.com/antigravity-public/antigravity-cli/"
    f"{T3_ANTIGRAVITY_VERSION}-{_VERSIONS.antigravity_build}/linux-x64/cli_linux_x64.tar.gz"
)
T3_ANTIGRAVITY_MANAGED_DIR = "/root/.t3/tools/antigravity-acp/linux-x64"
T3_ANTIGRAVITY_VERSION_DIR = (
    f"{T3_ANTIGRAVITY_MANAGED_DIR}/versions/{T3_ANTIGRAVITY_RELEASE_ID}"
)
T3_ANTIGRAVITY_BYTES = _VERSIONS.antigravity_bytes
T3_INSTALL_COMPLETE_JSON = (
    f'{{"releaseId":"{T3_ANTIGRAVITY_RELEASE_ID}","version":"{T3_ANTIGRAVITY_VERSION}",'
    f'"executable":{{"name":"antigravity","bytes":{T3_ANTIGRAVITY_BYTES}}}}}'
)
T3_ACTIVE_JSON = f'{{"releaseId":"{T3_ANTIGRAVITY_RELEASE_ID}"}}'

# The values a manifest step may reference with `{{ name }}` or that `NodeStep` renders.
VERSION_CONTEXT: dict[str, str | int] = {
    "node_major": NODE_MAJOR,
    "node_version": NODE_VERSION,
    "node_sha256": NODE_SHA256,
    "node_size_bytes": NODE_SIZE_BYTES,
    "node_tar_url": NODE_TAR_URL,
    "pnpm": PNPM_VERSION,
    "ruff": RUFF_VERSION,
    "sops": SOPS_VERSION,
    "sops_sha256": SOPS_SHA256,
    "sops_url": SOPS_URL,
    "opencode_sha512": OPENCODE_SHA512,
    "opencode_tarball_url": OPENCODE_TARBALL_URL,
    "yq": YQ_VERSION,
    "yq_sha256": _VERSIONS.yq_sha256,
    "cloudflared_version": _VERSIONS.cloudflared_version,
    "cloudflared_sha256": _VERSIONS.cloudflared_sha256,
    "uv_version": _VERSIONS.uv_version,
    "uv_sha256": _VERSIONS.uv_sha256,
    "ruff_wheel_sha256": _VERSIONS.ruff_wheel_sha256,
    "android_cmdline_tools_sha1": _VERSIONS.android_cmdline_tools_sha1,
    "android_platform_tools_version": _VERSIONS.android_platform_tools_version,
    "android_platform_tools_sha1": _VERSIONS.android_platform_tools_sha1,
    "android_platforms_34_sha1": _VERSIONS.android_platforms_34_sha1,
    "android_build_tools_34_sha1": _VERSIONS.android_build_tools_34_sha1,
    "android_cmake_version": ANDROID_CMAKE_VERSION,
    "android_cmake_sha1": ANDROID_CMAKE_SHA1,
    "android_cmake_url": ANDROID_CMAKE_URL,
    "android_ndk_version": ANDROID_NDK_VERSION,
    "android_ndk_sha1": ANDROID_NDK_SHA1,
    "android_ndk_url": ANDROID_NDK_URL,
    "chrome_version": CHROME_VERSION,
    "chrome_sha256": CHROME_SHA256,
    "chrome_url": CHROME_DEB_URL,
    "pnpm_tarball_url": PNPM_TARBALL_URL,
    "pnpm_sha512": _VERSIONS.pnpm_sha512,
    "modal_wheel_sha256": _VERSIONS.modal_wheel_sha256,
    "ngrok_version": _VERSIONS.ngrok_version,
    "ngrok_sha512": _VERSIONS.ngrok_sha512,
    "ngrok_tarball_url": NGROK_TARBALL_URL,
    "codex_tarball_url": CODEX_TARBALL_URL,
    "codex_sha512": _VERSIONS.codex_sha512,
    "claude_code_tarball_url": CLAUDE_CODE_TARBALL_URL,
    "claude_code_sha512": _VERSIONS.claude_code_sha512,
    "gh_version": GH_VERSION,
    "gh_sha256": GH_SHA256,
    "gh_tar_url": GH_TAR_URL,
    "t3_version": T3_VERSION,
    "t3_sha256": T3_SHA256,
    "codex_version": CODEX_VERSION,
    "claude_code_version": CLAUDE_CODE_VERSION,
    "antigravity_version": T3_ANTIGRAVITY_VERSION,
    "antigravity_sha512": T3_ANTIGRAVITY_SHA512,
    "antigravity_bytes": T3_ANTIGRAVITY_BYTES,
    "playwright_version": _VERSIONS.playwright_version,
    "t3_tar_url": T3_TAR_URL,
    "t3_antigravity_url": T3_ANTIGRAVITY_URL,
    "t3_antigravity_managed_dir": T3_ANTIGRAVITY_MANAGED_DIR,
    "t3_antigravity_version_dir": T3_ANTIGRAVITY_VERSION_DIR,
    "t3_install_complete_json": T3_INSTALL_COMPLETE_JSON,
    "t3_active_json": T3_ACTIVE_JSON,
}
