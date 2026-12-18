"""Bootstrap orchestration: verify an Official Release and run existing host deployment commands."""

from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from typing import Callable

from ._models import BootstrapDraft, OnboardingStep

SCRUBBED_ENV_KEYS = (
    "GH_TOKEN", "GITHUB_TOKEN", "GH_ORG_NAME", "GH_ORG", "GHCR_TOKEN", "GHCR_USERNAME",
    "GHCR_OWNER", "GHCR_REPO", "DOCKERHUB_OWNER", "FACTORY_GITHUB_CAPABILITY", "FACTORY_GITHUB_TOKEN_URL",
)
INSTALL_STEPS: tuple[tuple[str, str], ...] = (
    ("release", "Verify Official Release and checksummed source"),
    ("deployment-backend", "Bootstrap Deployment Backend"),
    ("resources", "Deploy Resource Plane"),
    ("caddy", "Bootstrap Host Ingress Proxy wildcard"),
    ("dashboard", "Deploy Core Factory Stack"),
    ("deployer", "Deploy Deployment Dashboard"),
)
GITHUB_SECRET_PATTERNS = (
    re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{10,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{10,}\b"),
)


def redacted(text: str, secrets: tuple[str, ...] = ()) -> str:
    value = str(text or "")
    for secret in secrets:
        if secret:
            value = value.replace(secret, "[redacted]")
    for pattern in GITHUB_SECRET_PATTERNS:
        value = pattern.sub("[redacted]", value)
    return value[:500]


def default_runner(argv: list[str], *, env: dict[str, str], cwd: str) -> None:
    """Run one existing modal-sandbox command from the verified Official Release source checkout."""
    try:
        result = subprocess.run(
            [sys.executable, "-m", "sandbox.main", *argv],
            env=env,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=3600,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"{argv[0]} step could not run: {type(exc).__name__}.") from None
    if result.returncode != 0:
        lines = [line.strip() for line in (result.stderr or result.stdout or "").splitlines() if line.strip()]
        detail = lines[-1] if lines else f"exited {result.returncode}"
        raise RuntimeError(detail)


def _install_commands(commit: str, draft: BootstrapDraft) -> list[tuple[str, list[str]]]:
    del draft
    return [
        ("deployment-backend", ["infra", "deployment-backend", "bootstrap", "--commit", commit]),
        ("resources", ["infra", "deploy", "--commit", commit]),
        ("caddy", ["infra", "caddy", "--bootstrap", "--wildcard"]),
        ("dashboard", ["infra", "dashboard", "--commit", commit]),
        ("deployer", ["infra", "deployer", "--commit", commit]),
    ]


def build_install_env(
    draft: BootstrapDraft,
    *,
    source_root: Path,
    manifest_url: str,
    cache_dir: Path | None = None,
) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key not in SCRUBBED_ENV_KEYS}
    key_path = Path(draft.ssh_key_path).expanduser().resolve()
    pythonpath = os.pathsep.join([str(source_root / "sandboxes"), str(source_root)])
    if env.get("PYTHONPATH"):
        pythonpath = pythonpath + os.pathsep + env["PYTHONPATH"]
    env.update({
        "APPS_BASE_DOMAIN": draft.apps_base_domain,
        "WEB_UI_USERNAME": draft.dashboard_username,
        "WEB_UI_PASSWORD": draft.dashboard_password,
        "FACTORY_HOST_SSH_HOST": draft.ssh_host,
        "FACTORY_HOST_SSH_USER": draft.ssh_user,
        "FACTORY_HOST_SSH_PORT": str(draft.ssh_port),
        "FACTORY_HOST_SSH_KEY": str(key_path),
        "FACTORY_DEPLOYMENT_CHANNEL": "official-release",
        "FACTORY_RELEASE_MANIFEST_URL": manifest_url,
        "PYTHONPATH": pythonpath,
    })
    if cache_dir is not None:
        env["FACTORY_RELEASE_CACHE_DIR"] = str(cache_dir)
    if draft.cloudflare_dns_api_token:
        env["CLOUDFLARE_DNS_API_TOKEN"] = draft.cloudflare_dns_api_token
    else:
        env.pop("CLOUDFLARE_DNS_API_TOKEN", None)
    return env


def run_install(
    draft: BootstrapDraft,
    *,
    channel,
    runner: Callable[..., None] = default_runner,
    on_step: Callable[[str, str, str | None], None] | None = None,
) -> tuple[object, str]:
    """Verify the release, fetch its source, run the host bootstrap commands, and record success."""
    def update(step_id: str, status: str, detail: str | None = None) -> None:
        if on_step is not None:
            on_step(step_id, status, detail)

    secrets = draft.secret_values()
    update("release", "running")
    verified = channel.resolve(version=draft.release_version, verify_images=True)
    manifest = verified.manifest
    update("release", "succeeded", f"Official Release {manifest.version} ({manifest.commit[:7]}) verified")
    with tempfile.TemporaryDirectory(prefix="factory-onboarding-release-") as temporary:
        source_root = Path(temporary) / "source"
        channel.fetch_source(verified, source_root)
        update("release", "succeeded", f"Official Release {manifest.version} ({manifest.commit[:7]}) verified and extracted")
        manifest_url = getattr(verified, "manifest_url", None) or channel.manifest_url
        env = build_install_env(
            draft, source_root=source_root, manifest_url=manifest_url,
            cache_dir=getattr(channel, "cache_dir", None),
        )
        for step_id, argv in _install_commands(manifest.commit, draft):
            update(step_id, "running")
            try:
                runner(argv, env=dict(env), cwd=str(source_root))
            except Exception as exc:  # noqa: BLE001 - map error without leaking secrets
                message = redacted(str(exc), secrets) or f"{step_id} failed"
                update(step_id, "failed", message)
                raise RuntimeError(message) from None
            update(step_id, "succeeded")
    channel.record_applied(verified)
    return verified, f"https://{draft.apps_base_domain}"
