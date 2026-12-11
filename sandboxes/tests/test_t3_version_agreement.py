"""Agreement tests ensuring every runtime image shares one T3 release pin."""

from __future__ import annotations

import re
from pathlib import Path

import shared.image as image_pkg
from shared.image import T3_SHA256, T3_TAR_URL, T3_VERSION

ROOT = Path(__file__).resolve().parents[2]
RUNTIME_DOCKERFILE = ROOT / "sandboxes/automation-runtime/Dockerfile"
BACKEND_DOCKERFILE = ROOT / "sandboxes/Dockerfile"


def test_current_t3_version_is_exported_by_the_sandbox_image():
    assert T3_VERSION == "0.1.15"
    assert T3_TAR_URL == (
        "https://github.com/pingdotgg/t3code/releases/download/v0.1.15/"
        "t3-0.1.15-linux-x64.tar.gz"
    )
    assert {"T3_VERSION", "T3_TAR_URL", "T3_SHA256"}.issubset(image_pkg.__all__)


def test_automation_runtime_checks_its_pinned_t3_release_checksum():
    dockerfile = RUNTIME_DOCKERFILE.read_text(encoding="utf-8")
    version = re.search(r"^ARG T3_VERSION=(.+)$", dockerfile, re.MULTILINE)
    checksum = re.search(r"^ARG T3_SHA256=(.+)$", dockerfile, re.MULTILINE)

    assert version is not None and version.group(1) == T3_VERSION
    assert checksum is not None and checksum.group(1) == T3_SHA256
    download = re.search(r'^RUN curl -fsSL "([^"]+)" -o /tmp/t3.tar.gz', dockerfile, re.MULTILINE)
    assert download is not None
    assert download.group(1).replace("${T3_VERSION}", T3_VERSION) == T3_TAR_URL
    assert 'echo "${T3_SHA256}  /tmp/t3.tar.gz" | sha256sum -c -' in dockerfile


def test_sandbox_t3_layer_verifies_before_extracting_and_removes_archive():
    from shared.image._sandbox import _t3_runtime_layer

    class Recorder:
        def __init__(self):
            self.commands = None

        def run_commands(self, *commands):
            self.commands = commands
            return self

        def add_local_file(self, *_args, **_kwargs):
            return self

    recorder = Recorder()
    _t3_runtime_layer(recorder)
    commands = recorder.commands
    archive = commands.index(f"curl -fsSL {T3_TAR_URL} -o /tmp/t3.tar.gz")
    verify = commands.index(f"echo '{T3_SHA256}  /tmp/t3.tar.gz' | sha256sum -c -")
    extract = commands.index("tar -xzf /tmp/t3.tar.gz -C /opt/t3 --strip-components=1")
    remove = commands.index("rm -f /tmp/t3.tar.gz")
    link = commands.index("ln -sf /opt/t3/t3 /usr/local/bin/t3")
    patch = commands.index(next(command for command in commands if command.startswith("python3 -c '")))
    assert archive < verify < extract < remove < link < patch


def test_factory_backend_and_host_server_share_the_same_t3_release_pin():
    dockerfile = BACKEND_DOCKERFILE.read_text(encoding="utf-8")
    stage = dockerfile.split("FROM debian:bookworm-slim AS t3-runtime", 1)[1].split("FROM python:3.12-slim AS backend-base", 1)[0]
    version = re.search(r"^ARG T3_VERSION=(.+)$", stage, re.MULTILINE)
    checksum = re.search(r"^ARG T3_SHA256=(.+)$", stage, re.MULTILINE)

    assert version is not None and version.group(1) == T3_VERSION
    assert checksum is not None and checksum.group(1) == T3_SHA256
    download = re.search(r'^RUN apt-get update .*?curl -fsSL "([^"]+)" -o /tmp/t3.tar.gz', stage, re.MULTILINE | re.DOTALL)
    assert download is not None
    assert download.group(1).replace("${T3_VERSION}", T3_VERSION) == T3_TAR_URL
    assert 'echo "${T3_SHA256}  /tmp/t3.tar.gz" | sha256sum -c -' in stage
