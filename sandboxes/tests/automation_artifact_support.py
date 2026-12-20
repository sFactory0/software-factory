"""Build validated host-side bundle artifacts for publication tests."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from sandbox.automations._bundle import (
    BUNDLE_FILENAME,
    METADATA_FILENAME,
    BundleArtifact,
    artifact_directory,
)


def make_artifact(
    root,
    run,
    *,
    base="a" * 40,
    head="b" * 40,
    content=b"fixture bundle",
) -> BundleArtifact:
    directory = artifact_directory(root, run.id)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / BUNDLE_FILENAME
    path.write_bytes(content)
    digest = hashlib.sha256(content).hexdigest()
    metadata = {
        "schema": 1,
        "run_id": run.id,
        "publication_id": getattr(run, "publication_id", None) or run.id,
        "base_commit": base,
        "head_commit": head,
        "bundle": BUNDLE_FILENAME,
        "size_bytes": len(content),
        "sha256": digest,
    }
    (directory / METADATA_FILENAME).write_text(
        json.dumps(metadata, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    return BundleArtifact(Path(path), run.id, base, head, len(content), digest)
