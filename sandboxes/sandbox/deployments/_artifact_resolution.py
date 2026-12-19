"""Resolve input-addressed GHCR and Docker Hub artifacts to immutable digests and source provenance."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
import base64
import hashlib
import os
import time
from typing import Any

import httpx

from shared.image._dockerfile import DOCKER_HUB
from shared.image._registry import RegistryError, published_digest as docker_hub_digest

from ._ghcr import (
    IMAGES_WORKFLOW_FILE, _dispatch_workflow, _parse_ghcr_image_ref, _wait_for_workflow_run,
    resolve_ghcr_coordinates,
)

_MANIFEST_ACCEPT = ", ".join((
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
))
_INDEX_TYPES = frozenset({
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
})
_REVISION_LABELS = (
    "org.opencontainers.image.revision",
    "org.sfactory.source-commit",
)


@dataclass(frozen=True)
class _Reference:
    registry: str
    base: str
    repository: str
    tag: str
    docker_hub: bool


def _parse_reference(reference: str) -> _Reference:
    clean = reference.strip()
    if clean.startswith(f"{DOCKER_HUB}/"):
        body = clean[len(DOCKER_HUB) + 1:]
        if ":" not in body:
            raise ValueError(f"Docker Hub image reference must include an explicit tag: '{reference}'.")
        repository, tag = body.rsplit(":", 1)
        if repository.count("/") != 1 or not tag:
            raise ValueError(f"Invalid Docker Hub image reference: '{reference}'.")
        return _Reference("Docker Hub", "https://registry-1.docker.io", repository, tag, True)
    repository, tag = _parse_ghcr_image_ref(reference)
    return _Reference("GHCR", "https://ghcr.io", repository, tag, False)


def _registry_token(client: httpx.Client, ref: _Reference, gh_token: str | None) -> str:
    if ref.docker_hub:
        response = client.get(
            "https://auth.docker.io/token",
            params={"service": "registry.docker.io", "scope": f"repository:{ref.repository}:pull"},
            timeout=30,
        )
    else:
        headers: dict[str, str] = {}
        if gh_token:
            basic = base64.b64encode(f"x-access-token:{gh_token}".encode()).decode("ascii")
            headers["Authorization"] = f"Basic {basic}"
        response = client.get(
            f"https://ghcr.io/token?scope=repository:{ref.repository}:pull&service=ghcr.io",
            headers=headers, timeout=30,
        )
    response.raise_for_status()
    token = response.json().get("token")
    if not token:
        raise RuntimeError(f"{ref.registry} token endpoint did not return a bearer token for {ref.repository}.")
    return str(token)


def _get_manifest(client: httpx.Client, ref: _Reference, reference: str, token: str) -> tuple[str, httpx.Response]:
    response = client.get(
        f"{ref.base}/v2/{ref.repository}/manifests/{reference}",
        headers={"Authorization": f"Bearer {token}", "Accept": _MANIFEST_ACCEPT},
        timeout=30,
    )
    if response.status_code == 404:
        return "", response
    response.raise_for_status()
    digest = response.headers.get("docker-content-digest") or "sha256:" + hashlib.sha256(response.content).hexdigest()
    return digest, response


def _manifest_digest(client: httpx.Client, reference: str, *, gh_token: str | None) -> str | None:
    ref = _parse_reference(reference)
    if ref.docker_hub:
        try:
            return docker_hub_digest(f"{DOCKER_HUB}/{ref.repository}", ref.tag, http_client=client)
        except RegistryError as exc:
            raise RuntimeError(str(exc)) from None
    token = _registry_token(client, ref, gh_token)
    response = client.head(
        f"{ref.base}/v2/{ref.repository}/manifests/{ref.tag}",
        headers={"Authorization": f"Bearer {token}", "Accept": _MANIFEST_ACCEPT},
        timeout=30,
    )
    if response.status_code == 404:
        return None
    response.raise_for_status()
    return response.headers.get("docker-content-digest") or None


def _image_payload(client: httpx.Client, ref: _Reference, payload: dict[str, Any], token: str,
                   *, depth: int = 0) -> tuple[dict[str, Any], str]:
    media = str(payload.get("mediaType") or "")
    if media in _INDEX_TYPES and depth == 0:
        manifests = payload.get("manifests") or []
        chosen = next(
            (item for item in manifests if (item.get("platform") or {}).get("architecture") == "amd64"
             and (item.get("platform") or {}).get("os") == "linux"),
            manifests[0] if manifests else None,
        )
        if not isinstance(chosen, dict) or not chosen.get("digest"):
            raise RuntimeError(f"{ref.registry} image index did not name a usable manifest.")
        child_digest, child = _get_manifest(client, ref, str(chosen["digest"]), token)
        if not child_digest:
            raise RuntimeError(f"{ref.registry} image index manifest disappeared.")
        return _image_payload(client, ref, child.json(), token, depth=1)
    return payload, media


def _config_labels(client: httpx.Client, ref: _Reference, config_digest: str, token: str) -> dict[str, str]:
    response = client.get(
        f"{ref.base}/v2/{ref.repository}/blobs/{config_digest}",
        headers={"Authorization": f"Bearer {token}"}, timeout=30, follow_redirects=True,
    )
    response.raise_for_status()
    config = response.json().get("config") if isinstance(response.json(), dict) else None
    labels = config.get("Labels") if isinstance(config, dict) else None
    return {str(k): str(v) for k, v in labels.items()} if isinstance(labels, dict) else {}


def resolve_registry_artifact(reference: str, *, gh_token: str | None,
                              http_client: httpx.Client) -> dict[str, str] | None:
    """A verified tag resolves to its digest and the commit that originally built those inputs."""
    ref = _parse_reference(reference)
    token = _registry_token(http_client, ref, gh_token)
    digest, response = _get_manifest(http_client, ref, ref.tag, token)
    if not digest:
        return None
    payload = response.json() if response.content else {}
    if not isinstance(payload, dict):
        payload = {}
    source_commit = None
    if payload:
        image, _ = _image_payload(http_client, ref, payload, token)
        config = image.get("config") if isinstance(image.get("config"), dict) else {}
        config_digest = str(config.get("digest") or "")
        if config_digest:
            labels = _config_labels(http_client, ref, config_digest, token)
            source_commit = next((labels[name] for name in _REVISION_LABELS if labels.get(name)), None)
    return {"digest": digest, "source_commit": source_commit or ""}


def pinned_reference(reference: str, digest: str) -> str:
    return f"{reference}@{digest}" if digest else reference


def ensure_deployment_artifacts(
    plan: Mapping[str, Any], *, gh_token: str | None, env: Mapping[str, str] | None = None,
    ref: str = "main", timeout_secs: int = 1800, poll_interval: float = 10.0,
    log: Callable[[str], None] = print, http_client: httpx.Client | None = None,
    sleep_fn: Callable[[float], None] = time.sleep, clock_fn: Callable[[], float] = time.monotonic,
    stack: str = "factory",
) -> dict[str, Any]:
    """Verifies or builds the plan's input-addressed artifacts, then resolves immutable provenance."""
    components: dict[str, dict[str, Any]] = plan["components"]
    env_map = env or {}
    token = (gh_token or "").strip() or None
    manifest_token = (env_map.get("GHCR_TOKEN") or os.environ.get("GHCR_TOKEN") or token or "").strip() or None
    owner = plan.get("owner") or env_map.get("GHCR_OWNER") or env_map.get("GH_ORG_NAME") or "YoungMahesh"
    repo = plan.get("repo") or env_map.get("GHCR_REPO") or "software-factory"
    owner, repo = resolve_ghcr_coordinates(env_map, owner=owner, repo=repo)
    own_client = http_client is None
    client = http_client or httpx.Client(timeout=30)
    try:
        missing_before = {
            name for name, item in components.items()
            if _manifest_digest(client, item["reference"], gh_token=manifest_token) is None
        }
        if missing_before:
            commit = str(plan.get("commit") or "")
            if not commit:
                raise RuntimeError("Artifact plan has no pinned source commit.")
            if token is None:
                raise RuntimeError(
                    f"GHCR image(s) missing for {commit[:7]} ({', '.join(sorted(missing_before))}), "
                    "and GH_TOKEN is not configured to dispatch GitHub Actions build."
                )
            dispatched_at = _dispatch_workflow(
                client, owner=owner, repo=repo, workflow_file=IMAGES_WORKFLOW_FILE,
                inputs={"commit": commit, "stack": stack, "selective": "true"},
                ref=ref, gh_token=token, label=f"{commit[:7]} (stack={stack}, selective)", log=log,
            )
            _wait_for_workflow_run(
                client, owner=owner, repo=repo, workflow_file=IMAGES_WORKFLOW_FILE, commit=commit,
                dispatched_at=dispatched_at, gh_token=token, timeout_secs=timeout_secs,
                poll_interval=poll_interval, log=log, sleep_fn=sleep_fn, clock_fn=clock_fn,
            )
        artifacts: list[dict[str, Any]] = []
        image_vars: dict[str, str] = {}
        outcomes: list[dict[str, Any]] = []
        missing_after: list[str] = []
        for name, item in components.items():
            resolved = resolve_registry_artifact(item["reference"], gh_token=manifest_token, http_client=client)
            if resolved is None:
                missing_after.append(item["reference"])
                continue
            digest = resolved["digest"]
            reference = pinned_reference(item["reference"], digest)
            source_commit = resolved["source_commit"] or None
            artifacts.append({
                "component": name,
                "fingerprint": item["fingerprint"],
                "digest": digest,
                "source_commit": source_commit,
                "reference": reference,
                "package": item["package"],
                "kind": item["kind"],
            })
            if item.get("env_var"):
                image_vars[item["env_var"]] = reference
            outcomes.append({
                "component": name,
                "action": "built" if name in missing_before else "reused",
                "status": "passed",
                "fingerprint": item["fingerprint"],
                "digest": digest,
                "source_commit": source_commit,
            })
        if missing_after:
            raise RuntimeError(f"Workflow completed but artifact(s) remain missing: {', '.join(missing_after)}")
        image_vars.update(plan.get("markers") or {})
        log(
            f"✓ Factory artifacts verified for {str(plan.get('commit') or '')[:7]}: "
            f"{len(components) - len(missing_before)} reused, {len(missing_before)} built."
            if missing_before else
            f"✓ Factory artifacts verified for {str(plan.get('commit') or '')[:7]}: all reused."
        )
        return {
            "plan": dict(plan),
            "image_vars": image_vars,
            "artifacts": artifacts,
            "outcomes": outcomes,
            "built": sorted(missing_before),
            "reused": sorted(set(components) - missing_before),
        }
    finally:
        if own_client:
            client.close()
