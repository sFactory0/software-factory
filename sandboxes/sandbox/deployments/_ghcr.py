"""On-demand GHCR container image resolution, manifest checks, and workflow dispatch."""

from __future__ import annotations

import base64
import os
from pathlib import Path
import sys
import time
from typing import Callable, Mapping
from urllib.parse import urlsplit

import httpx

from ._workflow import (
    dispatch_workflow as _dispatch_workflow,
    wait_for_workflow_run as _wait_for_workflow_run,
)
from sandbox.stack_images import COMPONENTS_BY_NAME, GHCR_STACKS

DEFAULT_GHCR_OWNER = "YoungMahesh"
DEFAULT_GHCR_REPO = "software-factory"
IMAGES_WORKFLOW_FILE = "images.yml"

# stack -> (environment variable, image name) pairs, derived from the stack image table.
_STACK_IMAGE_VARS: dict[str, tuple[tuple[str, str], ...]] = {
    stack: tuple((COMPONENTS_BY_NAME[name].env_var, name) for name in names)
    for stack, names in GHCR_STACKS.items()
}

_MANIFEST_ACCEPT = ", ".join(
    (
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    )
)
# Statuses GHCR answers a pull it refuses with (issues #905 and #935).
_REFUSED_STATUSES = frozenset({401, 403})


class GhcrAuthorizationError(RuntimeError):
    """GHCR refused a pull with HTTP 401 or 403, from the pull-token request or the manifest check."""


class GhcrRegistryError(RuntimeError):
    """GHCR could not answer a pull-token or manifest request: another error status, a transport error, or no token."""


class GhcrDispatchUnavailableError(RuntimeError):
    """GHCR images are missing for a commit and GH_TOKEN is not set to dispatch the build workflow (issue #1014)."""


def _refused_pull(repository: str, status_code: int, *, token_sent: bool) -> GhcrAuthorizationError:
    """Names the repository, status and rejected token (by variable, never by value) and the supported path."""
    rejected = (
        "the GitHub token from GHCR_TOKEN or GH_TOKEN was rejected"
        if token_sent
        else "no GitHub token is set (GHCR_TOKEN and GH_TOKEN are unset)"
    )
    return GhcrAuthorizationError(
        f"GHCR refused access to {repository} (HTTP {status_code}): {rejected}. "
        "Deploy the Core Deployment Stack from the Factory Dashboard "
        "(Factory Settings → Deployment → Deploy Core Deployment Stack), or run "
        "`modal-sandbox infra deployment-backend upgrade --commit <sha>` from the Factory Host."
    )


def resolve_ghcr_coordinates(
    env: Mapping[str, str] | None = None,
    *,
    owner: str | None = None,
    repo: str | None = None,
) -> tuple[str, str]:
    """Resolves (owner, repo) preserving GitHub API casing while validating non-empty values."""
    src = env if env is not None else os.environ
    resolved_owner = (
        owner
        or src.get("GHCR_OWNER")
        or src.get("GH_ORG_NAME")
        or DEFAULT_GHCR_OWNER
    ).strip()
    resolved_repo = (repo or src.get("GHCR_REPO") or DEFAULT_GHCR_REPO).strip()
    return resolved_owner, resolved_repo


def build_stack_images(
    stack: Literal["dashboard", "resource-plane", "deployment-backend", "factory"],
    commit: str,
    *,
    env: Mapping[str, str] | None = None,
    owner: str | None = None,
    repo: str | None = None,
) -> dict[str, str]:
    """Returns env-var -> GHCR image reference map pinned to sha-<commit>."""
    if stack not in _STACK_IMAGE_VARS:
        raise ValueError(f"Unsupported GHCR image stack: {stack}")
    clean_commit = commit.strip()
    if not clean_commit:
        raise ValueError("Commit SHA is required to resolve GHCR image tags.")
    resolved_owner, resolved_repo = resolve_ghcr_coordinates(env, owner=owner, repo=repo)
    owner_lower = resolved_owner.lower()
    repo_lower = resolved_repo.lower()
    tag = f"sha-{clean_commit}"
    return {
        env_var: f"ghcr.io/{owner_lower}/{repo_lower}-{pkg_suffix}:{tag}"
        for env_var, pkg_suffix in _STACK_IMAGE_VARS[stack]
    }


def _parse_ghcr_image_ref(image_ref: str) -> tuple[str, str]:
    clean = image_ref.strip()
    if clean.startswith("ghcr.io/"):
        remainder = clean[len("ghcr.io/") :]
    else:
        parsed = urlsplit(f"https://{clean}")
        if parsed.netloc != "ghcr.io":
            raise ValueError(f"Unsupported container registry in '{image_ref}'; expected ghcr.io.")
        remainder = parsed.path.lstrip("/")
    if ":" not in remainder:
        raise ValueError(f"GHCR image reference must include an explicit tag: '{image_ref}'.")
    repository, tag = remainder.rsplit(":", 1)
    if "/" not in repository or not tag:
        raise ValueError(f"Invalid GHCR image reference: '{image_ref}'.")
    return repository, tag


def _fetch_ghcr_pull_token(
    client: httpx.Client,
    repository: str,
    *,
    gh_token: str | None = None,
) -> str:
    headers: dict[str, str] = {}
    if gh_token:
        basic = base64.b64encode(f"x-access-token:{gh_token}".encode("utf-8")).decode("ascii")
        headers["Authorization"] = f"Basic {basic}"
    try:
        resp = client.get(
            f"https://ghcr.io/token?scope=repository:{repository}:pull&service=ghcr.io",
            headers=headers,
            timeout=30,
        )
    except httpx.HTTPError as exc:
        raise GhcrRegistryError(
            f"GHCR token endpoint could not be reached for {repository} ({type(exc).__name__})."
        ) from exc
    if resp.status_code in _REFUSED_STATUSES:
        raise _refused_pull(repository, resp.status_code, token_sent=bool(gh_token))
    if not resp.is_success:
        raise GhcrRegistryError(f"GHCR token endpoint failed for {repository} (HTTP {resp.status_code}).")
    try:
        body = resp.json()
    except ValueError:
        body = None
    token = body.get("token") if isinstance(body, dict) else None
    if not token:
        raise GhcrRegistryError(
            f"GHCR token endpoint did not return a bearer token for {repository} (HTTP {resp.status_code})."
        )
    return str(token)


def check_ghcr_manifest_exists(
    image_ref: str,
    *,
    gh_token: str | None = None,
    http_client: httpx.Client | None = None,
) -> bool:
    """Checks via OCI Registry v2 HEAD whether image_ref manifest exists on ghcr.io."""
    repository, tag = _parse_ghcr_image_ref(image_ref)
    own_client = http_client is None
    client = http_client or httpx.Client(timeout=30)
    try:
        token = _fetch_ghcr_pull_token(client, repository, gh_token=gh_token)
        try:
            resp = client.head(
                f"https://ghcr.io/v2/{repository}/manifests/{tag}",
                headers={"Authorization": f"Bearer {token}", "Accept": _MANIFEST_ACCEPT},
                timeout=30,
            )
        except httpx.HTTPError as exc:
            raise GhcrRegistryError(
                f"GHCR manifest check for '{image_ref}' could not be completed ({type(exc).__name__})."
            ) from exc
        if resp.status_code == 200:
            return True
        if resp.status_code == 404:
            return False
        if resp.status_code in _REFUSED_STATUSES:
            raise _refused_pull(repository, resp.status_code, token_sent=bool(gh_token))
        raise GhcrRegistryError(f"GHCR manifest check for '{image_ref}' failed (HTTP {resp.status_code}).")
    finally:
        if own_client:
            client.close()


def ensure_stack_images(
    stack: Literal["dashboard", "resource-plane", "deployment-backend", "factory"],
    commit: str,
    *,
    gh_token: str | None = None,
    ghcr_token: str | None = None,
    owner: str | None = None,
    repo: str | None = None,
    ref: str = "main",
    env: Mapping[str, str] | None = None,
    timeout_secs: int = 1800,
    poll_interval: float = 10.0,
    log: Callable[[str], None] = print,
    http_client: httpx.Client | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    clock_fn: Callable[[], float] = time.monotonic,
) -> dict[str, str]:
    """Ensures sha-<commit> GHCR images exist for stack, dispatching GitHub Actions build if missing."""
    env_map = env or {}
    resolved_ghcr_token = (
        ghcr_token
        or env_map.get("GHCR_TOKEN")
        or os.environ.get("GHCR_TOKEN")
        or gh_token
        or env_map.get("GH_TOKEN")
        or os.environ.get("GH_TOKEN")
        or ""
    ).strip() or None
    resolved_owner, resolved_repo = resolve_ghcr_coordinates(env, owner=owner, repo=repo)
    images = build_stack_images(stack, commit, owner=resolved_owner, repo=resolved_repo)
    own_client = http_client is None
    client = http_client or httpx.Client(timeout=30)
    try:
        missing = [
            ref_val
            for ref_val in images.values()
            if not check_ghcr_manifest_exists(ref_val, gh_token=resolved_ghcr_token, http_client=client)
        ]
        if not missing:
            log(f"✓ Prebuilt GHCR images verified for {commit[:7]} ({stack}).")
            return images
        # Pulls take GHCR_TOKEN, then GH_TOKEN (resolved above); the workflow dispatch takes GH_TOKEN alone.
        if not gh_token or not gh_token.strip():
            raise GhcrDispatchUnavailableError(
                f"GHCR image(s) missing for {commit[:7]} ({', '.join(missing)}), "
                "and GH_TOKEN is not configured to dispatch GitHub Actions build."
            )
        dispatched_at = _dispatch_workflow(
            client,
            owner=resolved_owner,
            repo=resolved_repo,
            workflow_file=IMAGES_WORKFLOW_FILE,
            inputs={"commit": commit, "stack": stack},
            ref=ref,
            gh_token=gh_token.strip(),
            label=f"{commit[:7]} (stack={stack})",
            log=log,
        )
        _wait_for_workflow_run(
            client,
            owner=resolved_owner,
            repo=resolved_repo,
            workflow_file=IMAGES_WORKFLOW_FILE,
            commit=commit,
            dispatched_at=dispatched_at,
            gh_token=gh_token.strip(),
            timeout_secs=timeout_secs,
            poll_interval=poll_interval,
            log=log,
            sleep_fn=sleep_fn,
            clock_fn=clock_fn,
        )
        still_missing = [
            ref_val
            for ref_val in images.values()
            if not check_ghcr_manifest_exists(ref_val, gh_token=resolved_ghcr_token, http_client=client)
        ]
        if still_missing:
            raise GhcrRegistryError(
                f"Workflow completed but GHCR manifest(s) remain missing (HTTP 404): {', '.join(still_missing)}"
            )
        log(f"✓ GHCR images built and verified for {commit[:7]} ({stack}).")
        return images
    finally:
        if own_client:
            client.close()


def ensure_factory_images(
    commit: str,
    *,
    gh_token: str | None,
    checkout_root: Path,
    env: Mapping[str, str] | None = None,
    ref: str = "main",
    timeout_secs: int = 1800,
    poll_interval: float = 10.0,
    log: Callable[[str], None] = print,
    http_client: httpx.Client | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    clock_fn: Callable[[], float] = time.monotonic,
) -> dict[str, str]:
    """Images a Deploy Factory Dashboard run needs before maintenance opens (ADR 0215, ADR 0221)."""
    from shared.image._dockerfile import environment_tags_for_checkout, published_repository, resolve_owner
    from shared.image._registry import published_digest as docker_hub_digest

    env_map = env or {}
    token = (gh_token or "").strip() or None
    manifest_token = (env_map.get("GHCR_TOKEN") or os.environ.get("GHCR_TOKEN") or token or "").strip() or None
    owner, repo = resolve_ghcr_coordinates(env)
    images = build_stack_images("factory", commit, owner=owner, repo=repo)
    environment = [f"{published_repository(resolve_owner(env_map))}:{tag}" for tag in environment_tags_for_checkout(checkout_root)]
    own_client = http_client is None
    client = http_client or httpx.Client(timeout=30)
    try:
        def missing() -> list[str]:
            absent = [
                reference
                for reference in images.values()
                if not check_ghcr_manifest_exists(reference, gh_token=manifest_token, http_client=client)
            ]
            for reference in environment:
                repository, tag = reference.rsplit(":", 1)
                if docker_hub_digest(repository, tag, http_client=client) is None:
                    absent.append(reference)
            return absent

        absent = missing()
        if not absent:
            log(f"✓ Factory and environment images verified for {commit[:7]}.")
            return images
        if token is None:
            raise GhcrDispatchUnavailableError(
                f"Image(s) missing for {commit[:7]} ({', '.join(absent)}), "
                "and GH_TOKEN is not configured to dispatch GitHub Actions build."
            )
        dispatched_at = _dispatch_workflow(
            client,
            owner=owner,
            repo=repo,
            workflow_file=IMAGES_WORKFLOW_FILE,
            inputs={"commit": commit, "stack": "factory"},
            ref=ref,
            gh_token=token,
            label=f"{commit[:7]} (stack=factory)",
            log=log,
        )
        _wait_for_workflow_run(
            client,
            owner=owner,
            repo=repo,
            workflow_file=IMAGES_WORKFLOW_FILE,
            commit=commit,
            dispatched_at=dispatched_at,
            gh_token=token,
            timeout_secs=timeout_secs,
            poll_interval=poll_interval,
            log=log,
            sleep_fn=sleep_fn,
            clock_fn=clock_fn,
        )
        still = missing()
        if still:
            raise RuntimeError(f"Workflow completed but manifest(s) remain missing: {', '.join(still)}")
        log(f"✓ Factory and environment images built and verified for {commit[:7]}.")
        return images
    finally:
        if own_client:
            client.close()


def ghcr_registry_env(
    *sources: Mapping[str, str] | None,
) -> dict[str, str]:
    """Packs GHCR_TOKEN and optional GHCR_USERNAME from mapping sources or process env."""
    def _first(key: str) -> str:
        for src in sources:
            if src and src.get(key):
                val = str(src[key]).strip()
                if val:
                    return val
        return os.environ.get(key, "").strip()

    token = _first("GHCR_TOKEN") or _first("GH_TOKEN")
    if not token:
        return {}
    result = {"GHCR_TOKEN": token}
    username = _first("GHCR_USERNAME")
    if username:
        result["GHCR_USERNAME"] = username
    return result


def resolve_or_build_stack_images(
    stack: Literal["dashboard", "resource-plane", "deployment-backend", "factory"],
    target_sha: str | None,
    *,
    env: Mapping[str, str] | None = None,
    ensure_images_fn: Callable[..., dict[str, str]] | None = None,
    log: Callable[[str], None] = print,
    fallback_commit: str | None = None,
    enforce_pinned: bool | None = None,
) -> dict[str, str]:
    """Resolves sha-<commit> GHCR image refs, building on demand or failing closed on dirty trees."""
    env_map = env or {}
    gh_token = (env_map.get("GH_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()
    ghcr_token = (env_map.get("GHCR_TOKEN") or os.environ.get("GHCR_TOKEN") or "").strip()
    if ensure_images_fn is not None:
        return ensure_images_fn(
            stack,
            target_sha or fallback_commit or "latest",
            gh_token=gh_token or None,
            env=env_map,
            log=log,
        )
    if target_sha and len(target_sha.strip()) == 40:
        clean_sha = target_sha.strip()
        # Either token makes the registry answer decide the images (fail closed, ADR 0218 amendment 2026-12-26);
        # GHCR_TOKEN alone must not skip verification.
        if (ghcr_token or gh_token) and "pytest" not in sys.modules:
            return ensure_stack_images(
                stack, clean_sha, gh_token=gh_token or None, ghcr_token=ghcr_token or None, env=env_map, log=log,
            )
        return build_stack_images(stack, clean_sha, env=env_map)

    should_enforce = (
        ("pytest" not in sys.modules and "PYTEST_CURRENT_TEST" not in os.environ)
        if enforce_pinned is None
        else enforce_pinned
    )
    if should_enforce:
        raise ValueError(
            "Cannot deploy prebuilt GHCR images without a clean 40-character Git commit SHA; "
            "commit changes first or pass --local-build / --commit <sha>."
        )
    return {}
