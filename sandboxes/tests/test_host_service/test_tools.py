"""Pinned, checksum-verified host CLI tools for host-service releases (ADR 0248, S2.5)."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess

import pytest

from sandbox.host_service._tools import (
    DEFAULT_TOOL_PATH,
    HOST_CLI_TOOLS,
    HostCliTool,
    host_service_tools_env,
    install_metadata,
    metadata_text,
    render_install_script,
    tools_bin_dir,
    tools_dir,
    tools_metadata_path,
    tools_node_bin_dir,
    tools_path,
    tools_path_entries,
)

pytestmark = pytest.mark.slow_sandbox

RELEASE = "/opt/factory-backend/live/releases/v1.2.3-111111111111"


def _demo_tool(content: bytes, *, size_bytes: int | None = None) -> HostCliTool:
    return HostCliTool(
        name="demo",
        kind="binary",
        version="1.2.3",
        url="https://example.invalid/demo",
        digest_algorithm="sha256",
        digest=hashlib.sha256(content).hexdigest(),
        executables=("bin/demo",),
        size_bytes=size_bytes,
    )


def _run_with_fake_curl(tmp_path: Path, script: str, served: bytes) -> subprocess.CompletedProcess:
    bin_dir = tmp_path / "fake-bin"
    bin_dir.mkdir(exist_ok=True)
    curl = bin_dir / "curl"
    curl.write_text(
        "#!/bin/sh\n"
        "set -eu\n"
        'if [ "$#" -ne 4 ] || [ "$1" != "-fsSL" ] || [ "$3" != "-o" ]; then\n'
        '  printf \'%s\\n\' "unexpected curl arguments: $*" >&2\n'
        "  exit 2\n"
        "fi\n"
        'cp -- "$FAKE_CURL_SOURCE" "$4"\n',
        encoding="utf-8",
    )
    curl.chmod(0o755)
    source = tmp_path / "served.bin"
    source.write_bytes(served)
    script_path = tmp_path / "install.sh"
    script_path.write_text(script, encoding="utf-8")
    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "FAKE_CURL_SOURCE": str(source),
        "HOME": str(tmp_path / "home"),
    }
    return subprocess.run(
        ["bash", str(script_path)], env=env, capture_output=True, text=True, check=False
    )


def test_tools_path_helpers_keep_release_local_tools_before_existing_paths():
    assert tools_dir(RELEASE) == f"{RELEASE}/tools"
    assert tools_bin_dir(RELEASE) == f"{RELEASE}/tools/bin"
    assert tools_node_bin_dir(RELEASE) == f"{RELEASE}/tools/node/bin"
    assert tools_metadata_path(RELEASE) == f"{RELEASE}/tools/install.json"
    assert tools_path_entries(RELEASE) == (f"{RELEASE}/tools/bin", f"{RELEASE}/tools/node/bin")
    assert tools_path(RELEASE) == f"{RELEASE}/tools/bin:{RELEASE}/tools/node/bin:{DEFAULT_TOOL_PATH}"
    assert tools_path(RELEASE, base_path="/custom/bin") == (
        f"{RELEASE}/tools/bin:{RELEASE}/tools/node/bin:/custom/bin"
    )
    assert host_service_tools_env(RELEASE) == {
        "FACTORY_HOST_SERVICE": "1",
        "FACTORY_HOST_SERVICE_TOOLS_DIR": f"{RELEASE}/tools",
    }


def test_render_install_script_verifies_every_pinned_tool_before_use():
    script = render_install_script(RELEASE)

    assert script.startswith("# Install pinned, checksum-verified host CLI tools")
    assert "set -euo pipefail" in script
    assert "umask 077" in script
    assert 'trap cleanup EXIT' in script
    assert 'mv -T -- "$stage" "$tools"' in script
    assert "npx --yes" not in script
    assert "deb.nodesource.com" not in script
    assert "opencode.ai/v2/install" not in script
    assert 'printf \'%s\\n\' "Installed pinned host CLIs into $tools"' in script
    node = HOST_CLI_TOOLS[0]
    assert (
        f'curl -fsSL {node.url} -o "$work/node.tar.gz"' in script
    )
    assert f'stat -c %s "$work/node.tar.gz")" -ne {node.size_bytes}' in script
    assert 'if [ "$("$stage/node/bin/node" --version)" != v24.24.0 ]; then' in script
    assert (
        '"$stage/node/bin/npm" install --global --prefix "$stage/node" '
        "--no-audit --no-fund --loglevel=error --registry https://registry.npmjs.org/"
    ) in script
    for tool in HOST_CLI_TOOLS:
        assert tool.url in script
        assert tool.digest in script
        assert script.index(tool.url) < script.index(tool.digest), tool.name
        assert f"{tool.digest_algorithm}sum -c -" in script
        assert f'require_executable "$stage/{tool.executables[0]}"' in script


def test_install_metadata_records_every_pinned_tool_and_relative_paths():
    metadata = install_metadata()
    assert metadata["schema_version"] == 1
    assert metadata["path_entries"] == ["bin", "node/bin"]
    by_name = {tool["name"]: tool for tool in metadata["tools"]}
    assert set(by_name) == {tool.name for tool in HOST_CLI_TOOLS}
    assert by_name["node"]["version"] == "24.24.0"
    assert by_name["node"]["size_bytes"] == 58536341
    assert by_name["node"]["executables"] == ["node/bin/node", "node/bin/npm", "node/bin/npx"]
    assert by_name["codex"]["package"] == "@openai/codex"
    assert by_name["claude"]["package"] == "@anthropic-ai/claude-code"
    assert by_name["vercel"]["version"] == "69.1.0"
    assert by_name["sops"]["version"] == "v3.13.3"
    assert by_name["opencode"]["executables"] == ["bin/opencode"]
    assert by_name["antigravity"]["executable_bytes"] == 338625512
    assert by_name["t3"]["executables"] == ["bin/t3"]
    assert json.loads(metadata_text()) == metadata


@pytest.mark.parametrize("release", ["relative/release", "/", "//", "/opt/../", "/opt/bad\nrelease"])
def test_tools_paths_refuse_unsafe_release_directories(release):
    with pytest.raises(ValueError, match="release directory|filesystem root"):
        tools_dir(release)
    with pytest.raises(ValueError, match="release directory|filesystem root"):
        render_install_script(release)


def test_render_install_script_refuses_duplicate_tools_and_npm_without_node():
    demo = _demo_tool(b"demo")
    with pytest.raises(ValueError, match="unique"):
        render_install_script(RELEASE, tools=[demo, demo])
    npm = next(tool for tool in HOST_CLI_TOOLS if tool.kind == "npm")
    with pytest.raises(ValueError, match="Node"):
        render_install_script(RELEASE, tools=[npm])


def test_full_install_script_has_valid_shell_syntax(tmp_path):
    script_path = tmp_path / "install.sh"
    script_path.write_text(render_install_script(RELEASE), encoding="utf-8")
    result = subprocess.run(
        ["bash", "-n", str(script_path)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr


def test_install_script_installs_verified_binary_metadata_and_cleans_temp_files(tmp_path):
    release = tmp_path / "release"
    release.mkdir()
    content = b"#!/bin/sh\nprintf 'demo 1.2.3\\n'\n"
    tool = _demo_tool(content, size_bytes=len(content))

    result = _run_with_fake_curl(
        tmp_path, render_install_script(str(release), tools=[tool]), content
    )

    assert result.returncode == 0, result.stderr
    installed = release / "tools" / "bin" / "demo"
    assert installed.read_bytes() == content
    assert os.access(installed, os.X_OK)
    metadata = json.loads((release / "tools" / "install.json").read_text(encoding="utf-8"))
    assert metadata["path_entries"] == ["bin"]
    assert metadata["tools"] == [
        {
            "name": "demo",
            "kind": "binary",
            "version": "1.2.3",
            "url": "https://example.invalid/demo",
            "sha256": tool.digest,
            "executables": ["bin/demo"],
            "size_bytes": len(content),
        }
    ]
    assert sorted(path.name for path in release.iterdir()) == ["tools"]


def test_install_script_fails_closed_on_digest_mismatch_and_cleans_up(tmp_path):
    release = tmp_path / "release"
    release.mkdir()
    expected = b"#!/bin/sh\necho expected\n"
    tool = _demo_tool(expected, size_bytes=len(expected))

    result = _run_with_fake_curl(
        tmp_path, render_install_script(str(release), tools=[tool]), b"tampered"
    )

    assert result.returncode != 0
    assert not (release / "tools").exists()
    assert list(release.iterdir()) == []


def test_install_script_fails_closed_on_size_mismatch_and_cleans_up(tmp_path):
    release = tmp_path / "release"
    release.mkdir()
    content = b"#!/bin/sh\necho expected\n"
    tool = _demo_tool(content, size_bytes=len(content) + 1)

    result = _run_with_fake_curl(tmp_path, render_install_script(str(release), tools=[tool]), content)

    assert result.returncode != 0
    assert "download size does not match" in result.stderr
    assert not (release / "tools").exists()
    assert list(release.iterdir()) == []


def test_install_script_refuses_existing_tools_directory_without_overwriting(tmp_path):
    release = tmp_path / "release"
    existing = release / "tools"
    existing.mkdir(parents=True)
    (existing / "keep.txt").write_text("old release tools", encoding="utf-8")
    tool = _demo_tool(b"demo")
    script = render_install_script(str(release), tools=[tool])

    result = _run_with_fake_curl(tmp_path, script, b"demo")

    assert result.returncode != 0
    assert "already exists" in result.stderr
    assert (existing / "keep.txt").read_text(encoding="utf-8") == "old release tools"
    assert sorted(path.name for path in release.iterdir()) == ["tools"]
