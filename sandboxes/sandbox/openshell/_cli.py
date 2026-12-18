"""Render, package and name the OpenShell environment image built from the shared Image Manifest."""

from __future__ import annotations

import argparse
from pathlib import Path

from ._image import DEFAULT_LAYERS, build_context, dockerfile, published_repository, published_tag, resolve_owner


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="modal-sandbox openshell",
        description="Render the OpenShell environment image built from the shared Image Manifest.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    render = sub.add_parser("dockerfile", help="Print the generated Dockerfile.")
    render.add_argument("--layer", action="append", default=[], help="Extra manifest layer id.")
    context = sub.add_parser("context", help="Write the build context as a gzipped tar.")
    context.add_argument("output", type=Path)
    context.add_argument("--layer", action="append", default=[], help="Extra manifest layer id.")
    name = sub.add_parser("reference", help="Print the public Docker Hub reference of the published image.")
    name.add_argument("--owner", default=None, help="Docker Hub namespace. Defaults to DOCKERHUB_OWNER, then the public namespace.")
    name.add_argument("--layer", action="append", default=[], help="Extra manifest layer id.")
    args = parser.parse_args(argv)
    layers = tuple(dict.fromkeys((*DEFAULT_LAYERS, *args.layer)))
    if args.command == "dockerfile":
        print(dockerfile(layers=layers))
        return 0
    if args.command == "reference":
        print(f"{published_repository(args.owner or _default_owner())}:{published_tag(layers=layers)}")
        return 0
    args.output.write_bytes(build_context(layers=layers))
    print(f"Wrote {args.output}")
    return 0


def _default_owner() -> str:
    return resolve_owner()
