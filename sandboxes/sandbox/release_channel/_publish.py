"""Maintainer CLI and helpers that build one Official Release manifest from published images.

This is run by the maintainer-only workflow with the repository-scoped GITHUB_TOKEN.
Consumers never need any GitHub credential; every image reference and the source archive
must resolve and pull anonymously before the manifest is published.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Any
from urllib.parse import quote

import httpx

from ._plan import ENVIRONMENT_COMPONENTS, IMAGE_ENV_VARS
from ._models import OfficialReleaseManifest, format_validation_error
from pydantic import ValidationError

RELEASE_ASSET_ARCHIVE = "software-factory-{version}.tar.gz"


def _anonymous_manifest_digest(client: httpx.Client, repository: str, reference: str) -> str:
    """Resolve one published tag's digest using only anonymous registry pulls."""
    if repository.startswith("docker.io/"):
        from shared.image._registry import RegistryError, published_digest

        try:
            digest = published_digest(repository, reference, http_client=client)
        except RegistryError as exc:
            raise RuntimeError(f"Docker Hub could not resolve {repository}:{reference}: {exc}") from None
        if digest is None:
            raise RuntimeError(
                f"{repository}:{reference} is not anonymously pullable on Docker Hub. "
                "Run the Development Sandbox Environment Image workflow for this commit and make the repository "
                "public before publishing the Official Release."
            )
        return digest
    path = repository.removeprefix("ghcr.io/")
    token_response = client.get(
        f"https://ghcr.io/token?scope=repository:{path}:pull&service=ghcr.io",
        headers={"User-Agent": "software-factory-release-publisher"},
    )
    if token_response.status_code != 200:
        raise RuntimeError(
            f"GHCR anonymous token failed for {path} (HTTP {token_response.status_code}). "
            "Make the package public in GitHub Packages."
        )
    token = str(token_response.json().get("token") or "")
    if not token:
        raise RuntimeError(f"GHCR returned no anonymous token for {path}; the package is not public.")
    response = client.head(
        f"https://ghcr.io/v2/{path}/manifests/{reference}",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": ", ".join((
                "application/vnd.oci.image.index.v1+json",
                "application/vnd.docker.distribution.manifest.list.v2+json",
                "application/vnd.oci.image.manifest.v1+json",
                "application/vnd.docker.distribution.manifest.v2+json",
            )),
            "User-Agent": "software-factory-release-publisher",
        },
    )
    if response.status_code != 200:
        raise RuntimeError(
            f"{repository}:{reference} is not anonymously pullable (HTTP {response.status_code}). "
            "Run images.yml for this commit and make the package public before publishing the Official Release."
        )
    digest = response.headers.get("docker-content-digest", "").strip().lower()
    if not digest.startswith("sha256:"):
        raise RuntimeError(f"GHCR returned no digest for {path}:{reference}.")
    return digest


def build_manifest(
    *,
    owner: str,
    repo: str,
    version: str,
    commit: str,
    source_url: str,
    source_file: Path,
    root: Path,
    dockerhub_owner: str | None = None,
    http_client: httpx.Client | None = None,
) -> dict[str, Any]:
    import hashlib

    from shared.image._dockerfile import environment_tags_for_checkout, published_repository, resolve_owner

    if not version.startswith("v"):
        version = f"v{version}"
    source_file = Path(source_file)
    if not source_file.is_file():
        raise RuntimeError(f"Source archive not found: {source_file}")
    source_sha = hashlib.sha256(source_file.read_bytes()).hexdigest()
    owner_lower = owner.strip().lower()
    env_repository = published_repository(dockerhub_owner or resolve_owner())
    env_tags = environment_tags_for_checkout(Path(root))
    images: dict[str, dict[str, str]] = {}
    own = http_client is None
    client = http_client or httpx.Client(timeout=30, follow_redirects=True)
    try:
        for component in (*IMAGE_ENV_VARS, *ENVIRONMENT_COMPONENTS):
            if component in ENVIRONMENT_COMPONENTS:
                repository = env_repository
                tag = env_tags[0 if component == "environment-default" else 1]
            else:
                package = "resources-web" if component == "resources-web" else component
                repository = f"ghcr.io/{owner_lower}/software-factory-{package}"
                tag = f"sha-{commit}"
            digest = _anonymous_manifest_digest(client, repository, tag)
            images[component] = {"repository": repository, "tag": tag, "digest": digest}
    finally:
        if own:
            client.close()
    payload = {
        "schema_version": 1,
        "channel": "official",
        "version": version,
        "release_tag": version,
        "commit": commit,
        "published_at": __import__("datetime").datetime.now(__import__("datetime").UTC)
        .replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "source": {
            "url": source_url,
            "sha256": source_sha,
            "filename": source_file.name,
        },
        "images": images,
    }
    try:
        manifest = OfficialReleaseManifest.model_validate(payload)
    except ValidationError as exc:
        raise RuntimeError("Invalid generated Official Release manifest: " + format_validation_error(exc)) from None
    return manifest.model_dump(mode="json")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="sandbox.release_channel._publish")
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build", help="Build and validate an Official Release manifest from public images.")
    build.add_argument("--root", type=Path, default=Path("."))
    build.add_argument("--owner", required=True)
    build.add_argument("--repo", default="software-factory")
    build.add_argument("--dockerhub-owner", default=None)
    build.add_argument("--version", required=True)
    build.add_argument("--commit", required=True)
    build.add_argument("--source-url", required=True)
    build.add_argument("--source-file", type=Path, required=True)
    build.add_argument("--output", type=Path, required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "build":
            version = args.version if args.version.startswith("v") else f"v{args.version}"
            source_name = RELEASE_ASSET_ARCHIVE.format(version=version)
            payload = build_manifest(
                owner=args.owner,
                repo=args.repo,
                version=version,
                commit=args.commit,
                source_url=args.source_url,
                source_file=args.source_file,
                root=args.root,
                dockerhub_owner=args.dockerhub_owner,
            )
            import json

            args.output.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            print(f"Wrote Official Release manifest {args.output} for {version} ({len(payload['images'])} images).")
            return 0
    except Exception as exc:  # noqa: BLE001 - CLI reports one safe error
        print(f"Official Release publish failed: {exc}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
