"""Render, package and name the OpenShell environment image built from the shared Image Manifest.

`--image playwright` selects the Playwright companion image (ADR 0231), which the same CI action builds and pushes.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from shared.image import playwright_build_context, playwright_dockerfile, playwright_reference

from ._image import DEFAULT_LAYERS, build_context, dockerfile, published_repository, published_tag, resolve_owner

IMAGES = ("environment", "playwright")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="modal-sandbox openshell",
        description="Render the OpenShell environment image built from the shared Image Manifest.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    render = sub.add_parser("dockerfile", help="Print the generated Dockerfile.")
    render.add_argument("--image", choices=IMAGES, default="environment", help="Which published image to render.")
    render.add_argument("--layer", action="append", default=[], help="Extra manifest layer id.")
    context = sub.add_parser("context", help="Write the build context as a gzipped tar.")
    context.add_argument("output", type=Path)
    context.add_argument("--image", choices=IMAGES, default="environment", help="Which published image to package.")
    context.add_argument("--layer", action="append", default=[], help="Extra manifest layer id.")
    name = sub.add_parser("reference", help="Print the public Docker Hub reference of the published image.")
    name.add_argument("--owner", default=None, help="Docker Hub namespace. Defaults to DOCKERHUB_OWNER, then the public namespace.")
    name.add_argument("--image", choices=IMAGES, default="environment", help="Which published image to name.")
    name.add_argument("--layer", action="append", default=[], help="Extra manifest layer id.")
    args = parser.parse_args(argv)
    if args.image == "playwright":
        if args.layer:
            parser.error("--layer applies only to the environment image")
        return _playwright(args)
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


def _playwright(args: argparse.Namespace) -> int:
    if args.command == "dockerfile":
        print(playwright_dockerfile())
    elif args.command == "reference":
        print(playwright_reference(args.owner))
    else:
        args.output.write_bytes(playwright_build_context())
        print(f"Wrote {args.output}")
    return 0


def _default_owner() -> str:
    return resolve_owner()
