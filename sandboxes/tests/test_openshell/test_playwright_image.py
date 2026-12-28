"""The Playwright companion image is generated from the Image Manifest and named by its fingerprint (ADR 0231)."""

from __future__ import annotations

import hashlib
import io
import tarfile

import pytest

from shared.image import _playwright
from shared.image._dockerfile import dockerfile
from shared.image._manifest import manifest
from shared.image._playwright import (
    PLAYWRIGHT_REPOSITORY,
    playwright_build_context,
    playwright_dockerfile,
    playwright_published_repository,
    playwright_reference,
    playwright_tag,
)
from sandbox.openshell._cli import main

pytestmark = pytest.mark.slow_sandbox


def test_the_companion_image_is_a_standalone_playwright_base_with_its_pinned_runner():
    text = playwright_dockerfile()
    assert text.splitlines()[2] == "FROM ubuntu:24.04"
    assert "ENV PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright" in text
    assert "https://nodejs.org/dist/v24.24.0/node-v24.24.0-linux-x64.tar.gz" in text
    assert "dde10a3a9dc4b3a942ecd0aef322dd9ed3ad869eebe7988cfba8101efd6ea937" in text
    assert "deb.nodesource.com" not in text
    assert "npm install -g playwright@1.66.1" in text
    assert "playwright install --with-deps chromium" in text
    assert "chmod -R a+rX /opt/ms-playwright" in text
    assert "WORKDIR /work" in text
    assert "COPY" not in text  # it copies no repository file, so the build context is the Dockerfile alone


def test_the_companion_image_carries_no_environment_layer():
    text = playwright_dockerfile()
    for environment_only in ("t3", "/opt/t3", "codex", "modal-env", "/sandbox", "USER 1000:1000"):
        assert environment_only not in text


def test_the_tag_is_the_fingerprint_of_the_generated_dockerfile():
    fingerprint = hashlib.sha256(playwright_dockerfile().encode("utf-8")).hexdigest()
    assert playwright_tag() == f"playwright-{fingerprint}"


def test_a_new_playwright_version_selects_a_new_tag(monkeypatch):
    before = playwright_tag()
    monkeypatch.setitem(_playwright.VERSION_CONTEXT, "playwright_version", "9.9.9")
    assert "npm install -g playwright@9.9.9" in playwright_dockerfile()
    assert playwright_tag() != before


def test_the_reference_names_the_companion_repository_and_the_fingerprint_tag():
    assert PLAYWRIGHT_REPOSITORY == "software-factory-playwright"
    assert playwright_published_repository("MyNamespace") == "docker.io/mynamespace/software-factory-playwright"
    assert playwright_reference("MyNamespace") == (
        f"docker.io/mynamespace/software-factory-playwright:{playwright_tag()}"
    )


def test_the_reference_is_a_different_repository_from_the_environment_image():
    environment = dockerfile()
    assert "software-factory-environment" not in playwright_reference("youngmahesh")
    assert "software-factory-playwright" in playwright_reference("youngmahesh")
    assert "PLAYWRIGHT_BROWSERS_PATH" not in environment


def test_the_build_context_is_the_dockerfile_alone():
    with tarfile.open(fileobj=io.BytesIO(playwright_build_context()), mode="r:gz") as archive:
        names = archive.getnames()
        dockerfile_text = archive.extractfile("Dockerfile").read().decode("utf-8")
    assert names == ["Dockerfile"]
    assert dockerfile_text == playwright_dockerfile()


def test_the_manifest_declares_the_pinned_companion_version():
    assert manifest.versions.playwright_version == "1.66.1"
    assert manifest.playwright_image.workdir == "/work"
    assert all(layer.id != "browser" for layer in manifest.layers)


def test_the_cli_names_the_companion_image_and_keeps_the_environment_reference(capsys):
    assert main(["reference", "--owner", "NS", "--image", "playwright"]) == 0
    assert capsys.readouterr().out.strip() == playwright_reference("NS")
    assert main(["reference", "--owner", "NS"]) == 0
    assert capsys.readouterr().out.strip().startswith("docker.io/ns/software-factory-environment:env-")


def test_the_cli_refuses_a_layer_for_the_companion_image(capsys):
    with pytest.raises(SystemExit):
        main(["reference", "--image", "playwright", "--layer", "modal_tooling"])
    assert "applies only to the environment image" in capsys.readouterr().err
