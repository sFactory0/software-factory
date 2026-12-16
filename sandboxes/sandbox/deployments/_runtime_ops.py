"""Small pure helpers for selective host deployment decisions and pre-maintenance image pulls."""

from __future__ import annotations

from collections.abc import Mapping
import hashlib
import shlex

HOST_PULL_ENV_VARS = (
    "FACTORY_BACKEND_IMAGE",
    "FACTORY_AUTOMATION_WORKER_IMAGE",
    "FACTORY_AUTOMATION_BASE_IMAGE",
    "DASHBOARD_WEB_IMAGE",
    "DEPLOYER_WEB_IMAGE",
)
CONFIG_KEYS = (
    "WEB_UI_USERNAME",
    "WEB_UI_PASSWORD",
    "APPS_BASE_DOMAIN",
    "GH_ORG_NAME",
    "GH_TOKEN",
    "FACTORY_DASHBOARD_VERCEL_PROJECT_ID",
    "FACTORY_DEPLOYER_VERCEL_PROJECT_ID",
)


def target_tag_refs(image_vars: Mapping[str, str]) -> list[str]:
    return sorted(
        str(image_vars[key]).split("@", 1)[0].strip()
        for key in HOST_PULL_ENV_VARS
        if image_vars.get(key, "").strip()
    )


def configuration_changed(previous: Mapping[str, str], values: Mapping[str, str]) -> bool:
    return any((previous.get(key) or "") != (values.get(key) or "") for key in CONFIG_KEYS)


def component_changes(previous: Mapping[str, str], image_vars: Mapping[str, str], *,
                      config_changed: bool = False) -> dict[str, bool]:
    def changed(marker: str) -> bool:
        current = (image_vars.get(marker) or "").strip()
        return not current or (previous.get(marker) or "").strip() != current

    backend = config_changed or changed("FACTORY_BACKEND_FINGERPRINT")
    dashboard = config_changed or changed("FACTORY_DASHBOARD_WEB_FINGERPRINT")
    deployer = config_changed or changed("FACTORY_DEPLOYER_WEB_FINGERPRINT")
    return {
        "backend": backend,
        "dashboard_web": dashboard,
        "deployer_web": deployer,
        "vercel_dashboard": config_changed or changed("FACTORY_DASHBOARD_VERCEL_FINGERPRINT"),
        "vercel_deployer": config_changed or changed("FACTORY_DEPLOYER_VERCEL_FINGERPRINT"),
    }


def pre_pull_command(refs: list[str], *, token: str, username: str) -> str:
    unique = list(dict.fromkeys(ref for ref in refs if ref))
    if not unique:
        return "true"
    login = ""
    if token:
        login = (
            f"printf '%s' {shlex.quote(token)} | docker login ghcr.io -u {shlex.quote(username or 'x-access-token')} "
            "--password-stdin >/dev/null && "
        )
    return login + " && ".join(f"docker pull {shlex.quote(ref)}" for ref in unique)


def pre_pull_images(runtime, commit: str) -> None:
    """Downloads every host image before maintenance closes, so the outage contains only replacement."""
    from pathlib import Path
    import tempfile
    from ._ghcr import ghcr_registry_env

    image_vars = getattr(runtime, "_image_vars", {}).get(commit) or {}
    refs = [str(image_vars[key]) for key in HOST_PULL_ENV_VARS if image_vars.get(key)]
    registry_env = ghcr_registry_env(runtime.values)
    token = registry_env.get("GHCR_TOKEN") or runtime.values.get("GH_TOKEN", "")
    username = registry_env.get("GHCR_USERNAME") or "x-access-token"
    with tempfile.TemporaryDirectory(prefix="factory-pull-") as tmp:
        cfg = runtime._vps_config(Path(tmp) / "vps-key")
        res = runtime._run_ssh(cfg, pre_pull_command(refs, token=token, username=username), timeout=900)
    if res.returncode != 0:
        raise RuntimeError(f"Failed pre-pulling Factory Host images: {res.stderr.strip() or res.stdout.strip()}")
    runtime.log(f"✓ Pre-pulled {len(set(refs))} Factory Host image reference(s) before maintenance.")


def reclaim_host_storage(runtime, commit: str) -> None:
    from ._host_storage import (
        MIN_FREE_BYTES, factory_image_cleanup_script, keep_image_refs, parse_cleanup_output,
    )
    from pathlib import Path
    import tempfile

    target_refs = target_tag_refs(getattr(runtime, "_image_vars", {}).get(commit) or {}) or None
    keep_refs = keep_image_refs(
        commit, runtime.values, getattr(runtime, "_previous_values", None), target_refs=target_refs,
    )
    with tempfile.TemporaryDirectory(prefix="factory-storage-") as tmp:
        cfg = runtime._vps_config(Path(tmp) / "vps-key")
        res = runtime._run_ssh(cfg, factory_image_cleanup_script(keep_refs), timeout=180)
    if res.returncode != 0:
        runtime.log(f"Warning: could not prune unused Factory stack images: {res.stderr.strip() or res.stdout.strip()}")
        return
    removed, free_bytes = parse_cleanup_output(res.stdout)
    if removed:
        runtime.log(f"✓ Removed {removed} unused Factory stack image tag(s) from the Factory Host.")
    if free_bytes is None:
        runtime.log("Warning: could not read the Factory Host's free disk space after pruning images.")
        return
    free_gib = free_bytes / 1024**3
    if free_bytes < MIN_FREE_BYTES:
        raise RuntimeError(
            f"Factory Host has only {free_gib:.1f} GiB free after pruning unused deployment images. "
            "Free disk space on the Factory Host before deploying."
        )
    runtime.log(f"✓ Factory Host has {free_gib:.1f} GiB free for image pulls.")



def config_fingerprint(values: Mapping[str, str]) -> str:
    payload = "\0".join(f"{key}={values.get(key, '')}" for key in CONFIG_KEYS)
    return hashlib.sha256(payload.encode()).hexdigest()


def target_fingerprints(plan: Mapping[str, str], values: Mapping[str, str]) -> dict[str, str]:
    config = config_fingerprint(values)
    groups = plan["groups"]

    def effective(group: str) -> str:
        return hashlib.sha256(f"{groups[group]}:{config}".encode()).hexdigest()

    return {
        "backend": effective("factory-backend"),
        "dashboard_web": effective("factory-dashboard-web"),
        "deployer_web": effective("deployment-dashboard-fallback"),
        "vercel_dashboard": effective("vercel-dashboard"),
        "vercel_deployer": effective("vercel-deployer"),
    }
