"""Pinned versions of the tools baked into sandbox images.

The pins live once, in `manifest.yaml`. This module exposes them under their
historical names and computes the URLs and JSON blobs that are derived from
them. An agreement test checks the other places that name a version.
"""

from ._manifest import manifest

_VERSIONS = manifest.versions

RUFF_VERSION = _VERSIONS.ruff
NODE_MAJOR = _VERSIONS.node_major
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

# The values a manifest `template` step may reference with `{{ name }}`.
VERSION_CONTEXT: dict[str, str | int] = {
    "node_major": NODE_MAJOR,
    "pnpm": PNPM_VERSION,
    "ruff": RUFF_VERSION,
    "sops": SOPS_VERSION,
    "sops_sha256": SOPS_SHA256,
    "sops_url": SOPS_URL,
    "opencode_sha512": OPENCODE_SHA512,
    "opencode_tarball_url": OPENCODE_TARBALL_URL,
    "yq": YQ_VERSION,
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
