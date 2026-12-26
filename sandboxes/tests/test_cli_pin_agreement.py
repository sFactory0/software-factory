"""Agreement tests: the SOPS and OpenCode pins name one artifact wherever they are installed or declared.

The Factory Backend Dockerfile repeats the Image Manifest's digests, and the host dev runner pins the SOPS digest for
its own platform. Each copy is checked against the manifest, the one authority, and each download is verified before
it is moved into place. The environment image's commands are pinned by test_image_run_commands_golden.py, and the
download registry by test_downloads.py."""

from __future__ import annotations

import re
from pathlib import Path

from shared.image._versions import OPENCODE_SHA512, OPENCODE_TARBALL_URL, SOPS_SHA256, SOPS_URL

ROOT = Path(__file__).resolve().parents[2]
BACKEND_DOCKERFILE = ROOT / "sandboxes/Dockerfile"
HOST_SOPS_MODULE = ROOT / "scripts/dev/sops.mjs"


def _backend_base_stage() -> str:
    """The Factory Backend's shared base stage, which holds the SOPS and OpenCode installs."""
    text = BACKEND_DOCKERFILE.read_text(encoding="utf-8")
    return text.split("FROM python:3.12-slim AS backend-base", 1)[1].split("FROM backend-base AS api", 1)[0]


def _assert_in_order(text: str, fragments: tuple[str, ...]) -> None:
    positions = [text.find(fragment) for fragment in fragments]
    assert all(position >= 0 for position in positions), dict(zip(fragments, positions))
    assert positions == sorted(positions), fragments


def test_backend_image_declares_the_manifest_sops_digest_and_verifies_before_installing():
    stage = _backend_base_stage()
    digest = re.search(r"^ARG SOPS_SHA256=(.+)$", stage, re.MULTILINE)
    assert digest is not None and digest.group(1) == SOPS_SHA256
    _assert_in_order(
        stage,
        (
            f"curl -fsSL {SOPS_URL} -o /tmp/sops",
            'echo "${SOPS_SHA256}  /tmp/sops" | sha256sum -c -',
            "install -m 0755 /tmp/sops /usr/local/bin/sops",
        ),
    )


def test_backend_image_fetches_the_manifest_opencode_package_and_verifies_before_extracting():
    stage = _backend_base_stage()
    digest = re.search(r"^ARG OPENCODE_SHA512=(.+)$", stage, re.MULTILINE)
    assert digest is not None and digest.group(1) == OPENCODE_SHA512
    _assert_in_order(
        stage,
        (
            f"curl -fsSL {OPENCODE_TARBALL_URL} -o /tmp/opencode.tgz",
            'echo "${OPENCODE_SHA512}  /tmp/opencode.tgz" | sha512sum -c -',
            "tar -xzf /tmp/opencode.tgz -C /tmp package/bin/opencode",
            "install -D -m 0755 /tmp/package/bin/opencode /root/.opencode/bin/opencode",
        ),
    )
    assert "opencode.ai/v2/install" not in BACKEND_DOCKERFILE.read_text(encoding="utf-8")


def test_host_sops_tool_pins_the_same_linux_x64_digest_as_the_images():
    match = re.search(r'"linux-x64": "([0-9a-f]{64})"', HOST_SOPS_MODULE.read_text(encoding="utf-8"))
    assert match is not None and match.group(1) == SOPS_SHA256


def test_both_images_disable_opencode_self_update_so_the_pinned_binary_keeps_running():
    from shared.image._dockerfile import dockerfile

    assert "    OPENCODE_DISABLE_AUTOUPDATE=1" in _backend_base_stage()
    assert "ENV OPENCODE_DISABLE_AUTOUPDATE=1" in dockerfile().splitlines()
