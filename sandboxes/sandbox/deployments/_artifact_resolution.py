"""Resolve input-addressed GHCR and Docker Hub artifacts; persist waiting checkpoints instead of polling."""

from __future__ import annotations

from collections.abc import Callable, Mapping
import hashlib
import os
from pathlib import Path
from typing import Any

import httpx

from shared.image._dockerfile import DOCKER_HUB, resolve_owner
from shared.image._registry import RegistryError, published_digest as docker_hub_digest

from ._artifacts import plan_from_checkout, stack_plan
from ._ghcr import (
    IMAGES_WORKFLOW_FILE, _STACK_IMAGE_VARS, build_stack_images, _dispatch_workflow,
    _fetch_ghcr_pull_token, _parse_ghcr_image_ref, resolve_ghcr_coordinates,
)
from ._progress import ProviderWaitFailed, WaitingCheckpoint, WaitingForProvider, _now_iso
from ._workflow import WorkflowPollingError, find_workflow_run_once, parse_gh_timestamp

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


class _Reference:
    def __init__(self, registry: str, base: str, repository: str, tag: str, docker_hub: bool):
        self.registry, self.base, self.repository = registry, base, repository
        self.tag, self.docker_hub = tag, docker_hub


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
    """A pull token for the reference; every failure raises a named registry error (ADR 0218, ADR 0221)."""
    if not ref.docker_hub:
        return _fetch_ghcr_pull_token(client, ref.repository, gh_token=gh_token)
    try:
        response = client.get(
            "https://auth.docker.io/token",
            params={"service": "registry.docker.io", "scope": f"repository:{ref.repository}:pull"},
            timeout=30,
        )
    except httpx.HTTPError as exc:
        raise RegistryError(
            f"Docker Hub token endpoint could not be reached for {ref.repository} ({type(exc).__name__})."
        ) from exc
    if not response.is_success:
        raise RegistryError(f"Docker Hub token endpoint failed for {ref.repository} (HTTP {response.status_code}).")
    try:
        body = response.json()
    except ValueError:
        body = None
    token = body.get("token") if isinstance(body, dict) else None
    if not token:
        raise RegistryError(
            f"Docker Hub token endpoint did not return a bearer token for {ref.repository} "
            f"(HTTP {response.status_code})."
        )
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
        return docker_hub_digest(f"{DOCKER_HUB}/{ref.repository}", ref.tag, http_client=client)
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


def build_stack_plan(stack: str, commit: str, *, env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """A minimal artifact plan for one declared GHCR image stack, referencing `sha-<commit>` tags.

    Selective images.yml builds (the mode prepare_deployment_artifacts dispatches) push only `input-<fingerprint>`
    tags, so this plan cannot be satisfied by one. Deploy Preview Factory uses checkout_stack_plan instead (#776).
    """
    env_map = env or {}
    owner, repo = resolve_ghcr_coordinates(env_map)
    images = build_stack_images(stack, commit, env=env_map, owner=owner, repo=repo)
    packages = {env_var: name for env_var, name in _STACK_IMAGE_VARS[stack]}
    components = {
        packages[env_var]: {
            "name": packages[env_var], "kind": "image", "env_var": env_var,
            "package": f"software-factory-{packages[env_var]}",
            "fingerprint": f"sha-{commit}", "tag": f"sha-{commit}", "reference": reference,
        }
        for env_var, reference in images.items()
    }
    return {"version": 1, "owner": owner, "repo": repo, "commit": commit, "components": components,
            "groups": {}, "markers": {}}


def checkout_stack_plan(stack: str, commit: str, checkout_root: Path, *,
                        env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """The input-addressed plan for one declared GHCR image stack, computed by the checkout at `commit` (ADR 0215).

    Each component references the `input-<fingerprint>` tag that its own inputs name, the tag selective builds push
    and reuse. A component the checkout does not plan fails closed: no `sha-<commit>` reference stands in for it.
    """
    if stack not in _STACK_IMAGE_VARS:
        raise ValueError(f"Unsupported GHCR image stack: {stack}")
    env_map = env or {}
    owner, repo = resolve_ghcr_coordinates(env_map)
    plan = plan_from_checkout(checkout_root, owner=owner, repo=repo, dockerhub_owner=resolve_owner(env_map))
    if plan.get("commit") != commit:
        raise RuntimeError(
            f"Pinned checkout is at {plan.get('commit') or 'no commit'}, not {commit}; refusing its artifact plan."
        )
    names = tuple(name for _env_var, name in _STACK_IMAGE_VARS[stack])
    absent = [name for name in names if name not in (plan.get("components") or {})]
    if absent:
        raise RuntimeError(f"Pinned checkout's artifact plan has no component(s): {', '.join(absent)}")
    return stack_plan(plan, names, ())


def _missing_components(plan: Mapping[str, Any], *, manifest_token: str | None,
                        client: httpx.Client) -> dict[str, str]:
    missing: dict[str, str] = {}
    for name, item in (plan.get("components") or {}).items():
        if _manifest_digest(client, item["reference"], gh_token=manifest_token) is None:
            missing[name] = item["reference"]
    return missing


def _resolution(plan: Mapping[str, Any], *, manifest_token: str | None, client: httpx.Client,
                missing_before: set[str], log: Callable[[str], None]) -> dict[str, Any]:
    components = plan["components"]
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
            "component": name, "fingerprint": item["fingerprint"], "digest": digest,
            "source_commit": source_commit, "reference": reference,
            "package": item["package"], "kind": item["kind"],
        })
        if item.get("env_var"):
            image_vars[item["env_var"]] = reference
        outcomes.append({
            "component": name, "action": "built" if name in missing_before else "reused",
            "status": "passed", "fingerprint": item["fingerprint"], "digest": digest,
            "source_commit": source_commit,
        })
    if missing_after:
        raise RuntimeError(f"Required artifact(s) remain missing: {', '.join(missing_after)}")
    image_vars.update(plan.get("markers") or {})
    commit = str(plan.get("commit") or "")
    log(
        f"✓ Factory artifacts verified for {commit[:7]}: "
        f"{len(components) - len(missing_before)} reused, {len(missing_before)} built."
        if missing_before else f"✓ Factory artifacts verified for {commit[:7]}: all reused."
    )
    return {
        "plan": dict(plan), "image_vars": image_vars, "artifacts": artifacts, "outcomes": outcomes,
        "built": sorted(missing_before), "reused": sorted(set(components) - missing_before),
    }


def check_build_wait(
    checkpoint: WaitingCheckpoint, *, gh_token: str | None, env: Mapping[str, str] | None = None,
    log: Callable[[str], None] = print, http_client: httpx.Client | None = None,
) -> tuple[str, WaitingCheckpoint, dict[str, Any] | None]:
    """Query GitHub once for a saved build checkpoint and verify required images when complete."""
    env_map = env or {}
    token = (gh_token or "").strip() or None
    manifest_token = (env_map.get("GHCR_TOKEN") or os.environ.get("GHCR_TOKEN") or token or "").strip() or None
    plan = checkpoint.plan
    components = plan.get("components") or {}
    if not components:
        cp = checkpoint.touched(error="The waiting build checkpoint has no artifact plan.", provider_state="failed")
        return "failed", cp, None
    owner = plan.get("owner") or env_map.get("GHCR_OWNER") or env_map.get("GH_ORG_NAME") or "YoungMahesh"
    repo = plan.get("repo") or env_map.get("GHCR_REPO") or "software-factory"
    owner, repo = resolve_ghcr_coordinates(env_map, owner=owner, repo=repo)
    dispatched_at = parse_gh_timestamp(checkpoint.workflow_dispatched_at) or parse_gh_timestamp(checkpoint.started_at)
    workflow_file = checkpoint.workflow_file or IMAGES_WORKFLOW_FILE
    if token is None:
        cp = checkpoint.touched(
            last_refresh_at=_now_iso(), error="GH_TOKEN is not configured to refresh build status.",
            provider_state="failed",
        )
        return "failed", cp, None
    if dispatched_at is None:
        cp = checkpoint.touched(
            last_refresh_at=_now_iso(), error="The waiting build checkpoint has no dispatch timestamp.",
            provider_state="failed",
        )
        return "failed", cp, None
    own_client = http_client is None
    client = http_client or httpx.Client(timeout=30)
    try:
        try:
            run = find_workflow_run_once(
                client, owner=owner, repo=repo, workflow_file=workflow_file,
                gh_token=token, dispatched_at=dispatched_at, run_id=checkpoint.workflow_run_id,
            )
        except (httpx.HTTPError, WorkflowPollingError) as exc:
            cp = checkpoint.touched(last_refresh_at=_now_iso(), error=f"Could not refresh GitHub build status: {exc}")
            return "waiting", cp, None
        now = _now_iso()
        if run is None:
            cp = checkpoint.touched(
                last_refresh_at=now, provider_state="not_found",
                error="No matching GitHub Actions workflow run was found yet.",
            )
            return "waiting", cp, None
        run_id = run.get("id")
        run_url = run.get("html_url") or checkpoint.workflow_run_url
        status_val = str(run.get("status") or "queued")
        cp = checkpoint.touched(
            last_refresh_at=now, workflow_run_id=int(run_id) if run_id is not None else checkpoint.workflow_run_id,
            workflow_run_url=run_url, provider_state=status_val, error=None,
        )
        log(f"GitHub Actions build run #{run_id}: {status_val}")
        if status_val != "completed":
            return "waiting", cp, None
        conclusion = str(run.get("conclusion") or "")
        if conclusion != "success":
            message = (
                f"GitHub Actions workflow '{workflow_file}' failed ({conclusion or 'unknown'}): "
                f"{run_url or 'no run URL'}"
            )
            return "failed", cp.touched(error=message, provider_state=f"completed:{conclusion or 'unknown'}"), None
        cp = cp.touched(provider_state="completed:success")
        try:
            missing = _missing_components(plan, manifest_token=manifest_token, client=client)
        except (httpx.HTTPError, RuntimeError, ValueError) as exc:
            return "failed", cp.touched(error=f"Could not verify built artifacts: {exc}"), None
        if missing:
            return "failed", cp.touched(
                error=f"Workflow completed but artifact(s) remain missing: {', '.join(sorted(missing.values()))}",
            ), None
        built = set(checkpoint.artifact_components) or set(components)
        resolution = _resolution(plan, manifest_token=manifest_token, client=client,
                                 missing_before=built, log=log)
        return "ready", cp.touched(error=None), resolution
    finally:
        if own_client:
            client.close()


def prepare_deployment_artifacts(
    plan: Mapping[str, Any], *, kind: str, stack: str, gh_token: str | None,
    env: Mapping[str, str] | None = None, ref: str = "main", log: Callable[[str], None] = print,
    http_client: httpx.Client | None = None, checkpoint: WaitingCheckpoint | None = None,
) -> dict[str, Any]:
    """Verify or dispatch the plan's artifacts once; raise a waiting checkpoint when a build is needed."""
    env_map = env or {}
    token = (gh_token or "").strip() or None
    manifest_token = (env_map.get("GHCR_TOKEN") or os.environ.get("GHCR_TOKEN") or token or "").strip() or None
    owner = plan.get("owner") or env_map.get("GHCR_OWNER") or env_map.get("GH_ORG_NAME") or "YoungMahesh"
    repo = plan.get("repo") or env_map.get("GHCR_REPO") or "software-factory"
    owner, repo = resolve_ghcr_coordinates(env_map, owner=owner, repo=repo)
    own_client = http_client is None
    client = http_client or httpx.Client(timeout=30)
    try:
        if checkpoint is not None and checkpoint.wait_kind == "build" and checkpoint.refresh_requested_at:
            outcome, updated, resolution = check_build_wait(
                checkpoint.touched(refresh_requested_at=None), gh_token=token, env=env_map,
                log=log, http_client=client,
            )
            if outcome == "waiting":
                raise WaitingForProvider(updated, updated.error or "Image build is still running. Refresh build status later.")
            if outcome == "failed":
                raise ProviderWaitFailed(updated, updated.error or "Image build failed.")
            assert resolution is not None
            return resolution
        missing_before = _missing_components(plan, manifest_token=manifest_token, client=client)
        if not missing_before:
            return _resolution(plan, manifest_token=manifest_token, client=client,
                               missing_before=set(), log=log)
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
        now = _now_iso()
        checkpoint = WaitingCheckpoint.create(
            wait_kind="build", kind=kind, stack=stack, commit=commit, plan=dict(plan),
            workflow_file=IMAGES_WORKFLOW_FILE, workflow_dispatched_at=dispatched_at.isoformat(),
            workflow_ref=ref, artifact_components=sorted(missing_before),
            artifact_references=sorted(missing_before.values()), provider_state="dispatched",
            started_at=now, updated_at=now,
        )
        log(
            f"Image build(s) requested for {commit[:7]} ({stack}); "
            "waiting for explicit Refresh build status."
        )
        raise WaitingForProvider(checkpoint, f"Waiting for GitHub Actions image build for {commit[:7]} ({stack}).")
    finally:
        if own_client:
            client.close()


def ensure_deployment_artifacts(
    plan: Mapping[str, Any], *, gh_token: str | None, env: Mapping[str, str] | None = None,
    ref: str = "main", timeout_secs: int = 1800, poll_interval: float = 10.0,
    log: Callable[[str], None] = print, http_client: httpx.Client | None = None,
    sleep_fn: Callable[[float], None] | None = None, clock_fn: Callable[[], float] | None = None,
    stack: str = "factory", kind: str = "deployment", checkpoint: WaitingCheckpoint | None = None,
) -> dict[str, Any]:
    """Compatibility entry point; never polls. Missing artifacts raise WaitingForProvider."""
    del timeout_secs, poll_interval, sleep_fn, clock_fn
    return prepare_deployment_artifacts(
        plan, kind=kind, stack=stack, gh_token=gh_token, env=env, ref=ref,
        log=log, http_client=http_client, checkpoint=checkpoint,
    )
