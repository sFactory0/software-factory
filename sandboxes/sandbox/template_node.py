"""Sync the App Template Dockerfiles to the sandbox image's Node major."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from sandbox.config import resolve_factory_root

DOCKERFILES = (
    Path("app-template/packages/web/payload/Dockerfile"),
)


def sync_template_node(root: Path | None = None) -> list[Path]:
    """Rewrite supported template image FROM lines from the shared image manifest."""
    factory_root = root if root is not None else resolve_factory_root()
    manifest_path = factory_root / "sandboxes/shared/image/manifest.yaml"
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    major = manifest["versions"]["node_major"]
    changed: list[Path] = []
    for relative in DOCKERFILES:
        path = factory_root / relative
        before = path.read_text(encoding="utf-8")
        after, count = re.subn(r"(?m)^(FROM node:)\d+(-alpine\b)", rf"\g<1>{major}\g<2>", before)
        if not count:
            raise ValueError(f"{relative}: no FROM node:<major>-alpine lines found")
        if after != before:
            path.write_text(after, encoding="utf-8")
            changed.append(path)
    return changed


def main() -> int:
    changed = sync_template_node()
    for path in changed:
        print(f"updated {path.as_posix()}")
    if not changed:
        print("App Template Dockerfiles already use the manifest Node major")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
