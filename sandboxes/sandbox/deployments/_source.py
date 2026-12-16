"""Resolve remote main once and materialize only exact, full commit identities."""

import base64
from pathlib import Path
import re
import subprocess


def validate_commit(commit):
    if not re.fullmatch(r"[0-9a-f]{40}", commit or ""):
        raise ValueError("An immutable full Git commit is required.")
    return commit


def _git(values, args, cwd=None):
    token = values.get("GH_TOKEN", "")
    org = values.get("GH_ORG_NAME", "")
    if not token or not re.fullmatch(r"[A-Za-z0-9_-]+", org):
        raise ValueError("GH_TOKEN and a valid GH_ORG_NAME are required for deployments.")
    auth = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    try:
        result = subprocess.run(["git", "-c", "credential.helper=", "-c",
            f"http.https://github.com/.extraheader=AUTHORIZATION: basic {auth}", *args],
            cwd=cwd, capture_output=True, text=True, timeout=180, check=False)
    except subprocess.TimeoutExpired:
        raise RuntimeError("GitHub source checkout timed out.") from None
    if result.returncode:
        raise RuntimeError("GitHub source checkout failed; verify repository access and the selected commit.")
    return result.stdout


def repository(values):
    return f"https://github.com/{values.get('GH_ORG_NAME', '')}/software-factory.git"


def resolve_main(values):
    from sandbox.release_channel import official_release_mode, release_channel, resolve_release_for_deployment

    if official_release_mode(values):
        channel = release_channel(values)
        release = resolve_release_for_deployment(values, channel=channel, verify_images=False)
        manifest = release.manifest if hasattr(release, "manifest") else release
        return validate_commit(manifest.commit)
    output = _git(values, ["ls-remote", repository(values), "refs/heads/main"])
    return validate_commit(output.split()[0] if output.strip() else None)


def checkout(destination: Path, commit: str, values):
    validate_commit(commit)
    from sandbox.release_channel import official_release_mode, release_channel

    if official_release_mode(values):
        channel = release_channel(values)
        release = channel.resolve(commit=commit, verify_images=False, current_version=None)
        return channel.fetch_source(release, destination)
    destination.mkdir(parents=True)
    _git(values, ["init", "-q"], destination)
    _git(values, ["remote", "add", "origin", repository(values)], destination)
    _git(values, ["fetch", "--depth", "1", "origin", commit], destination)
    _git(values, ["checkout", "--detach", "FETCH_HEAD"], destination)
    if _git(values, ["rev-parse", "HEAD"], destination).strip() != commit:
        raise RuntimeError("Checked-out source does not match the pinned deployment commit.")
    return destination
