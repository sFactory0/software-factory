"""Install the pinned, source-patched T3 runtime before any sandbox services start."""

from pathlib import Path

import modal


def install_t3_runtime(image: modal.Image) -> modal.Image:
    """Also upgrades filesystem snapshots; Modal caches the resulting image layer."""
    return image.apt_install("xz-utils").add_local_dir(
        Path(__file__).resolve().parent,
        "/opt/factory-t3-build",
        copy=True,
        ignore=["__pycache__", "*.pyc"],
    ).run_commands(
        "bash /opt/factory-t3-build/build.sh /opt/t3",
        "ln -sf /opt/t3/t3 /usr/local/bin/t3",
    )
