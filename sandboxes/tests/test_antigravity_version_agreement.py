"""Agreement tests: every Dockerfile and reported-version file names the Antigravity CLI pin from `manifest.yaml`.

The OAuth client, the layer golden fixtures and the docs table have their own guards (test_client_constants,
test_image_run_commands_golden, test_image_layers_pin, and `python -m sandbox.docgen --check`)."""

from __future__ import annotations

from pathlib import Path

from shared.image import T3_ANTIGRAVITY_SHA512, T3_ANTIGRAVITY_URL, T3_ANTIGRAVITY_VERSION

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILES = (ROOT / "sandboxes/Dockerfile",)
REPORTED_VERSION_FILES = (
    ROOT / "sandboxes/scripts/setup.sh",
    ROOT / "sandboxes/shared/startup.d/services/20-t3-server.sh",
)


def test_container_images_download_verify_and_only_then_extract_the_pinned_release():
    for dockerfile in DOCKERFILES:
        text = dockerfile.read_text(encoding="utf-8")
        download = text.index(f"curl -fsSL {T3_ANTIGRAVITY_URL} -o /tmp/antigravity.tar.gz")
        # The trailing ` \` anchors the check to the bare command: `|| true` appended to it would not match.
        verify = text.index(f'echo "{T3_ANTIGRAVITY_SHA512}  /tmp/antigravity.tar.gz" | sha512sum -c - \\\n')
        extract = text.index("tar -xzf /tmp/antigravity.tar.gz -C /usr/local/bin")
        assert download < verify < extract, dockerfile.name


def test_startup_and_setup_report_the_pinned_version():
    for path in REPORTED_VERSION_FILES:
        assert f'"version": "{T3_ANTIGRAVITY_VERSION}",' in path.read_text(encoding="utf-8"), path.name
