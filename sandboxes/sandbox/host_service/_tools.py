"""Pinned, checksum-verified host CLI tools for Factory Backend host-service releases (ADR 0248, S2.5).

The image-pin manifest is the one authority for every version and digest. This module turns those pins into a
release-local tools tree, a verified install script, and a small metadata record that a later Local Factory
systemd migration can reuse. Each release owns ``<release>/tools`` beside its ``.venv`` and ``.env``, so an
update or rollback switches the whole release, including its CLIs, without touching host system paths.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import json
import os
import re
import shlex
from typing import Any, Literal

from shared.image import _versions as versions
from shared.image._manifest import manifest

TOOLS_DIRNAME = "tools"
BIN_DIRNAME = "bin"
NODE_DIRNAME = "node"
NODE_BIN_PATH = f"{NODE_DIRNAME}/bin"
METADATA_FILENAME = "install.json"
METADATA_SCHEMA_VERSION = 1
HOST_SERVICE_ENV = "FACTORY_HOST_SERVICE"
TOOLS_DIR_ENV = "FACTORY_HOST_SERVICE_TOOLS_DIR"
DEFAULT_TOOL_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_RELATIVE_RE = re.compile(r"^[A-Za-z0-9._@+/-]+$")
_DIGEST_LENGTH = {"sha256": 64, "sha512": 128}
_HEX_RE = re.compile(r"^[0-9a-f]+$")
_TOOL_KINDS = frozenset({"node", "npm", "binary", "opencode", "antigravity", "t3"})


@dataclass(frozen=True)
class HostCliTool:
    """One pinned CLI installed into a release's tools directory."""

    name: str
    kind: Literal["node", "npm", "binary", "opencode", "antigravity", "t3"]
    version: str
    url: str
    digest_algorithm: Literal["sha256", "sha512"]
    digest: str
    executables: tuple[str, ...]
    size_bytes: int | None = None
    executable_bytes: int | None = None
    package: str | None = None
    package_json: str | None = None

    def __post_init__(self) -> None:
        if not _NAME_RE.fullmatch(self.name):
            raise ValueError(f"Invalid host CLI tool name: {self.name!r}.")
        if self.kind not in _TOOL_KINDS:
            raise ValueError(f"Invalid host CLI tool kind: {self.kind!r}.")
        if self.digest_algorithm not in _DIGEST_LENGTH:
            raise ValueError(f"Unsupported host CLI digest algorithm: {self.digest_algorithm!r}.")
        if (
            not _HEX_RE.fullmatch(self.digest)
            or len(self.digest) != _DIGEST_LENGTH[self.digest_algorithm]
        ):
            raise ValueError(f"Invalid {self.digest_algorithm} digest for host CLI tool {self.name}.")
        if not self.url.startswith("https://"):
            raise ValueError(f"Host CLI tool {self.name} must use an HTTPS download URL.")
        if not self.executables:
            raise ValueError(f"Host CLI tool {self.name} must name an executable.")
        for relative in self.executables:
            _require_relative(relative, self.name)
        if self.kind == "npm":
            if not self.package or not self.package_json:
                raise ValueError(f"npm host CLI tool {self.name} needs a package and package_json path.")
            _require_relative(self.package_json, self.name)
            if len(self.executables) != 1:
                raise ValueError(f"npm host CLI tool {self.name} must name exactly one executable.")
        if self.kind in {"binary", "opencode", "antigravity", "t3"} and len(self.executables) != 1:
            raise ValueError(f"Host CLI tool {self.name} must name exactly one executable.")
        for value in (self.size_bytes, self.executable_bytes):
            if value is not None and value < 1:
                raise ValueError(f"Host CLI tool {self.name} byte sizes must be positive.")


def _require_relative(path: str, name: str) -> None:
    if (
        not _RELATIVE_RE.fullmatch(path)
        or path.startswith("/")
        or any(part in {"", ".", ".."} for part in path.split("/"))
    ):
        raise ValueError(f"Host CLI tool {name} has an unsafe relative path: {path!r}.")


def _npm_tool(name: str, package: str, version: str, url: str, sha512: str, executable: str) -> HostCliTool:
    return HostCliTool(
        name=name, kind="npm", version=version, url=url, digest_algorithm="sha512", digest=sha512,
        executables=(executable,), package=package,
        package_json=f"node/lib/node_modules/{package}/package.json",
    )


def _binary_tool(
    name: str,
    kind: Literal["binary", "opencode", "antigravity", "t3"],
    version: str,
    url: str,
    digest_algorithm: Literal["sha256", "sha512"],
    digest: str,
    executable: str,
    *,
    executable_bytes: int | None = None,
) -> HostCliTool:
    return HostCliTool(
        name=name, kind=kind, version=version, url=url, digest_algorithm=digest_algorithm,
        digest=digest, executables=(executable,), executable_bytes=executable_bytes,
    )


HOST_NODE_TOOL = HostCliTool(
    name="node", kind="node", version=versions.NODE_VERSION, url=versions.NODE_TAR_URL,
    digest_algorithm="sha256", digest=versions.NODE_SHA256, size_bytes=versions.NODE_SIZE_BYTES,
    executables=("node/bin/node", "node/bin/npm", "node/bin/npx"),
)

HOST_NPM_TOOLS: tuple[HostCliTool, ...] = (
    _npm_tool("codex", "@openai/codex", manifest.versions.codex_version, versions.CODEX_TARBALL_URL,
              manifest.versions.codex_sha512, "node/bin/codex"),
    _npm_tool("claude", "@anthropic-ai/claude-code", manifest.versions.claude_code_version,
              versions.CLAUDE_CODE_TARBALL_URL, manifest.versions.claude_code_sha512, "node/bin/claude"),
    _npm_tool("vercel", "vercel", manifest.versions.vercel_version, versions.VERCEL_TARBALL_URL,
              manifest.versions.vercel_sha512, "node/bin/vercel"),
)

HOST_BINARY_TOOLS: tuple[HostCliTool, ...] = (
    _binary_tool("sops", "binary", versions.SOPS_VERSION, versions.SOPS_URL, "sha256",
                 versions.SOPS_SHA256, "bin/sops"),
    _binary_tool("opencode", "opencode", versions.OPENCODE_VERSION, versions.OPENCODE_TARBALL_URL,
                 "sha512", versions.OPENCODE_SHA512, "bin/opencode"),
    _binary_tool("antigravity", "antigravity", versions.T3_ANTIGRAVITY_VERSION,
                 versions.T3_ANTIGRAVITY_URL, "sha512", versions.T3_ANTIGRAVITY_SHA512, "bin/antigravity",
                 executable_bytes=versions.T3_ANTIGRAVITY_BYTES),
    _binary_tool("t3", "t3", versions.T3_VERSION, versions.T3_TAR_URL, "sha256", versions.T3_SHA256, "bin/t3"),
)

HOST_CLI_TOOLS: tuple[HostCliTool, ...] = (
    HOST_NODE_TOOL,
    *HOST_NPM_TOOLS,
    *HOST_BINARY_TOOLS,
)


def _clean_release_dir(release_dir: str | os.PathLike[str]) -> str:
    clean = os.fspath(release_dir).strip()
    if (
        not clean.startswith("/")
        or clean in {"/", "//"}
        or any(character in clean for character in "\x00\r\n")
    ):
        raise ValueError(f"A host CLI tools path needs an absolute non-root release directory: {release_dir!r}.")
    normalized = os.path.normpath(clean)
    if normalized == "/":
        raise ValueError(f"A host CLI tools path must not be the filesystem root: {release_dir!r}.")
    return normalized


def tools_dir(release_dir: str | os.PathLike[str]) -> str:
    return f"{_clean_release_dir(release_dir)}/{TOOLS_DIRNAME}"


def tools_bin_dir(release_dir: str | os.PathLike[str]) -> str:
    return f"{tools_dir(release_dir)}/{BIN_DIRNAME}"


def tools_node_dir(release_dir: str | os.PathLike[str]) -> str:
    return f"{tools_dir(release_dir)}/{NODE_DIRNAME}"


def tools_node_bin_dir(release_dir: str | os.PathLike[str]) -> str:
    return f"{tools_node_dir(release_dir)}/bin"


def tools_metadata_path(release_dir: str | os.PathLike[str]) -> str:
    return f"{tools_dir(release_dir)}/{METADATA_FILENAME}"


def tools_path_entries(release_dir: str | os.PathLike[str]) -> tuple[str, str]:
    return (tools_bin_dir(release_dir), tools_node_bin_dir(release_dir))


def tools_path(release_dir: str | os.PathLike[str], *, base_path: str | None = None) -> str:
    """The release tools directories followed by the existing or standard path."""
    base = (base_path or "").strip() or DEFAULT_TOOL_PATH
    return ":".join((*tools_path_entries(release_dir), base))


def host_service_tools_env(release_dir: str | os.PathLike[str]) -> dict[str, str]:
    """Environment markers that identify the installed host-service release and its release-local tools."""
    return {HOST_SERVICE_ENV: "1", TOOLS_DIR_ENV: tools_dir(release_dir)}


def _ordered_tools(tools: Sequence[HostCliTool]) -> tuple[HostCliTool, ...]:
    selected = tuple(tools)
    if not selected:
        raise ValueError("At least one host CLI tool is required.")
    names = [tool.name for tool in selected]
    if len(set(names)) != len(names):
        raise ValueError("Host CLI tool names must be unique.")
    if any(tool.kind == "npm" for tool in selected) and sum(
        1 for tool in selected if tool.kind == "node"
    ) != 1:
        raise ValueError("npm host CLI tools require exactly one Node tool.")
    order = {"node": 0, "npm": 1, "binary": 2, "opencode": 2, "antigravity": 2, "t3": 2}
    return tuple(sorted(selected, key=lambda tool: order[tool.kind]))


def _tool_metadata(tool: HostCliTool) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "name": tool.name,
        "kind": tool.kind,
        "version": tool.version,
        "url": tool.url,
        tool.digest_algorithm: tool.digest,
        "executables": list(tool.executables),
    }
    if tool.size_bytes is not None:
        entry["size_bytes"] = tool.size_bytes
    if tool.executable_bytes is not None:
        entry["executable_bytes"] = tool.executable_bytes
    if tool.package is not None:
        entry["package"] = tool.package
    if tool.package_json is not None:
        entry["package_json"] = tool.package_json
    return entry


def install_metadata(tools: Sequence[HostCliTool] | None = None) -> dict[str, Any]:
    selected = _ordered_tools(HOST_CLI_TOOLS if tools is None else tools)
    path_entries = [BIN_DIRNAME]
    if any(tool.kind in {"node", "npm"} for tool in selected):
        path_entries.append(NODE_BIN_PATH)
    return {
        "schema_version": METADATA_SCHEMA_VERSION,
        "path_entries": path_entries,
        "tools": [_tool_metadata(tool) for tool in selected],
    }


def metadata_text(tools: Sequence[HostCliTool] | None = None) -> str:
    return json.dumps(install_metadata(tools), indent=2, sort_keys=True) + "\n"


def _digest_line(tool: HostCliTool, path: str) -> str:
    return (
        f'printf \'%s  %s\\n\' {shlex.quote(tool.digest)} "{path}" '
        f"| {tool.digest_algorithm}sum -c -"
    )


def _download_lines(tool: HostCliTool, path: str) -> list[str]:
    lines = [
        f'curl -fsSL {shlex.quote(tool.url)} -o "{path}"',
        _digest_line(tool, path),
    ]
    if tool.size_bytes is not None:
        lines.extend(
            [
                f'if [ "$(stat -c %s "{path}")" -ne {tool.size_bytes} ]; then',
                f"  printf '%s\\n' {shlex.quote(f'{tool.name} download size does not match the pinned {tool.size_bytes} bytes.')} >&2",
                "  exit 1",
                "fi",
            ]
        )
    return lines


def _node_lines(tool: HostCliTool) -> list[str]:
    lines = _download_lines(tool, "$work/node.tar.gz")
    lines.extend(
        [
            f'mkdir -p -- "$stage/{NODE_DIRNAME}"',
            f'tar -xzf "$work/node.tar.gz" -C "$stage/{NODE_DIRNAME}" --strip-components=1 --no-same-owner',
            'rm -f -- "$work/node.tar.gz"',
            f'chmod 0755 -- "$stage/{NODE_BIN_PATH}/node"',
            f'if [ "$("$stage/{NODE_BIN_PATH}/node" --version)" != {shlex.quote("v" + tool.version)} ]; then',
            f"  printf '%s\\n' {shlex.quote(f'Node version does not match the pinned {tool.version}.')} >&2",
            "  exit 1",
            "fi",
            f'export PATH="$stage/{NODE_BIN_PATH}:$stage/{BIN_DIRNAME}:$PATH"',
            'export npm_config_cache="$work/npm-cache"',
            'export npm_config_userconfig="$work/npmrc"',
            'export npm_config_registry="https://registry.npmjs.org/"',
            'export npm_config_update_notifier="false"',
            'export npm_config_fund="false"',
            'export npm_config_audit="false"',
        ]
    )
    return lines


def _npm_lines(tool: HostCliTool) -> list[str]:
    archive = f"$work/{tool.name}.tgz"
    package_json = f"$stage/{tool.package_json}"
    version_script = (
        'process.stdout.write(JSON.parse(require("fs").readFileSync(process.argv[1], "utf8")).version)'
    )
    lines = _download_lines(tool, archive)
    lines.extend(
        [
            f'"$stage/{NODE_BIN_PATH}/npm" install --global --prefix "$stage/{NODE_DIRNAME}" '
            f"--no-audit --no-fund --loglevel=error --registry https://registry.npmjs.org/ \"{archive}\"",
            f'rm -f -- "{archive}"',
            f'installed_version=$("$stage/{NODE_BIN_PATH}/node" -e {shlex.quote(version_script)} "{package_json}")',
            f"if [ \"$installed_version\" != {shlex.quote(tool.version)} ]; then",
            f"  printf '%s\\n' {shlex.quote(f'{tool.name} version does not match the pinned {tool.version}.')} >&2",
            "  exit 1",
            "fi",
        ]
    )
    return lines


def _binary_lines(tool: HostCliTool) -> list[str]:
    archive = f"$work/{tool.name}.bin"
    lines = _download_lines(tool, archive)
    lines.extend(
        [
            f'install -D -m 0755 -- "{archive}" "$stage/{tool.executables[0]}"',
            f'rm -f -- "{archive}"',
        ]
    )
    return lines


def _opencode_lines(tool: HostCliTool) -> list[str]:
    archive = "$work/opencode.tgz"
    lines = _download_lines(tool, archive)
    lines.extend(
        [
            'mkdir -p -- "$work/opencode"',
            f'tar -xzf "{archive}" -C "$work/opencode" --no-same-owner package/bin/opencode',
            f'install -D -m 0755 -- "$work/opencode/package/bin/opencode" "$stage/{tool.executables[0]}"',
            f'rm -rf -- "$work/opencode" "{archive}"',
        ]
    )
    return lines


def _antigravity_lines(tool: HostCliTool) -> list[str]:
    archive = "$work/antigravity.tar.gz"
    lines = _download_lines(tool, archive)
    lines.extend(
        [
            'mkdir -p -- "$work/antigravity"',
            f'tar -xzf "{archive}" -C "$work/antigravity" --no-same-owner',
        ]
    )
    if tool.executable_bytes is not None:
        lines.extend(
            [
                f'if [ "$(stat -c %s "$work/antigravity/antigravity")" -ne {tool.executable_bytes} ]; then',
                f"  printf '%s\\n' {shlex.quote(f'Antigravity executable size does not match the pinned {tool.executable_bytes} bytes.')} >&2",
                "  exit 1",
                "fi",
            ]
        )
    lines.extend(
        [
            f'install -D -m 0755 -- "$work/antigravity/antigravity" "$stage/{tool.executables[0]}"',
            f'rm -rf -- "$work/antigravity" "{archive}"',
        ]
    )
    return lines


def _t3_lines(tool: HostCliTool) -> list[str]:
    archive = "$work/t3.tar.gz"
    lines = _download_lines(tool, archive)
    lines.extend(
        [
            'mkdir -p -- "$stage/t3"',
            f'tar -xzf "{archive}" -C "$stage/t3" --strip-components=1 --no-same-owner',
            'chmod 0755 -- "$stage/t3/t3"',
            'ln -s -- ../t3/t3 "$stage/bin/t3"',
            f'rm -f -- "{archive}"',
        ]
    )
    return lines


def render_install_script(
    release_dir: str | os.PathLike[str],
    *,
    tools: Sequence[HostCliTool] | None = None,
) -> str:
    """Render the fail-closed shell script that installs the pinned tools into ``<release>/tools``."""
    selected = _ordered_tools(HOST_CLI_TOOLS if tools is None else tools)
    release = _clean_release_dir(release_dir)
    lines = [
        "# Install pinned, checksum-verified host CLI tools for this release (ADR 0248 S2.5).",
        "set -euo pipefail",
        "umask 077",
        f"release={shlex.quote(release)}",
        f'tools="$release/{TOOLS_DIRNAME}"',
        'if [ -e "$tools" ]; then',
        "  printf '%s\\n' \"host-service release tools directory already exists: $tools\" >&2",
        "  exit 4",
        "fi",
        'if ! command -v curl >/dev/null 2>&1; then',
        "  printf '%s\\n' 'Installing pinned host CLIs needs curl on the Factory Host.' >&2",
        "  exit 127",
        "fi",
        "stage=",
        "work=",
        "cleanup() {",
        '  [ -z "$stage" ] || rm -rf -- "$stage"',
        '  [ -z "$work" ] || rm -rf -- "$work"',
        "}",
        "trap cleanup EXIT",
        'stage=$(mktemp -d -- "${tools}.tmp.XXXXXX")',
        'work=$(mktemp -d -- "${tools}.work.XXXXXX")',
        'mkdir -p -- "$stage/bin" "$work/home"',
        'export HOME="$work/home"',
        'touch -- "$work/npmrc"',
    ]
    for tool in selected:
        if tool.kind == "node":
            lines.extend(_node_lines(tool))
        elif tool.kind == "npm":
            lines.extend(_npm_lines(tool))
        elif tool.kind == "binary":
            lines.extend(_binary_lines(tool))
        elif tool.kind == "opencode":
            lines.extend(_opencode_lines(tool))
        elif tool.kind == "antigravity":
            lines.extend(_antigravity_lines(tool))
        elif tool.kind == "t3":
            lines.extend(_t3_lines(tool))
    lines.append("require_executable() {")
    lines.append('  if [ ! -x "$1" ]; then')
    lines.append('    printf \'%s\\n\' "Host CLI executable is missing or not executable: $1" >&2')
    lines.append("    exit 1")
    lines.append("  fi")
    lines.append("}")
    for tool in selected:
        for executable in tool.executables:
            lines.append(f'require_executable "$stage/{executable}"')
    lines.extend(
        [
            "cat > \"$stage/install.json\" <<'HOST_CLI_INSTALL_METADATA'",
            metadata_text(selected).rstrip("\n"),
            "HOST_CLI_INSTALL_METADATA",
            'rm -rf -- "$work"',
            'if [ -e "$tools" ]; then',
            "  printf '%s\\n' \"host-service release tools directory already exists: $tools\" >&2",
            "  exit 4",
            "fi",
            'mv -T -- "$stage" "$tools"',
            "trap - EXIT",
            'printf \'%s\\n\' "Installed pinned host CLIs into $tools"',
        ]
    )
    return "\n".join(lines) + "\n"


__all__ = [
    "BIN_DIRNAME",
    "DEFAULT_TOOL_PATH",
    "HOST_BINARY_TOOLS",
    "HOST_CLI_TOOLS",
    "HOST_NODE_TOOL",
    "HOST_NPM_TOOLS",
    "HOST_SERVICE_ENV",
    "METADATA_FILENAME",
    "METADATA_SCHEMA_VERSION",
    "NODE_BIN_PATH",
    "NODE_DIRNAME",
    "TOOLS_DIR_ENV",
    "TOOLS_DIRNAME",
    "HostCliTool",
    "host_service_tools_env",
    "install_metadata",
    "metadata_text",
    "render_install_script",
    "tools_bin_dir",
    "tools_dir",
    "tools_metadata_path",
    "tools_node_bin_dir",
    "tools_node_dir",
    "tools_path",
    "tools_path_entries",
]
