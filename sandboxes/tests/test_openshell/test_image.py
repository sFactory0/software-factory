from __future__ import annotations

import tarfile
import io

from sandbox.openshell._image import build_context, dockerfile, image_tag


def test_dockerfile_uses_the_shared_manifest_and_non_root_home():
    text = dockerfile(layers=("t3_opencode", "browser", "t3_runtime", "modal_tooling"))
    for expected in (
        "FROM ubuntu:24.04",
        "openssh-server",
        "t3-0.1.15-linux-x64.tar.gz",
        "@openai/codex@0.171.0",
        "/usr/local/bin/t3",
        "COPY factory /tmp/factory",
        "openshell-startup.sh",
        "ENV HOME=/sandbox",
        "USER 1000:1000",
        "install -D -m 0755 /tmp/factory/shared/t3-wrapper.sh /usr/local/bin/t3",
    ):
        assert expected in text
    assert "USER root" not in text


def test_build_context_carries_the_dockerfile_and_manifest_sources():
    payload = build_context(layers=("t3_runtime",))
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as archive:
        names = set(archive.getnames())
    assert "Dockerfile" in names
    assert "factory/shared/startup.sh" in names
    assert "factory/shared/openshell-startup.sh" in names
    assert "factory/shared/openshell-policy.yaml" in names
    assert "factory/shared/image/manifest.yaml" in names
    assert "factory/scripts/setup.sh" in names


def test_image_tag_is_stable_and_sorts_layers():
    assert image_tag("abc", ("t3_runtime", "browser")) == "software-factory-openshell:abc-browser-t3_runtime"
