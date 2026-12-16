"""Reclaim unused Factory stack images and require free space before a pull."""

from __future__ import annotations

import re
import shlex
from typing import Iterable, Mapping

from ._ghcr import build_stack_images

MIN_FREE_BYTES = 8 * 1024**3

# Images published by the dashboard stack's ``images.yml`` job. Other stacks (Resources Dashboard,
# Deployment Backend, T3 host) keep their own tags and are deliberately outside this cleanup.
FACTORY_STACK_PACKAGES = (
    "factory-backend",
    "automation-worker",
    "automation-runtime",
    "dashboard-web",
    "testing-runner",
)
STACK_IMAGE_ENV_VARS = (
    "FACTORY_BACKEND_IMAGE",
    "DASHBOARD_WEB_IMAGE",
    "FACTORY_AUTOMATION_WORKER_IMAGE",
    "FACTORY_AUTOMATION_BASE_IMAGE",
)

_OUTPUT_RE = re.compile(r"^(?P<key>REMOVED|FREE_BYTES)=(?P<value>\d+)$", re.MULTILINE)


def keep_image_refs(
    commit: str, *sources: Mapping[str, str] | None, target_refs: Iterable[str] | None = None,
) -> list[str]:
    """Image refs for the pinned release plus every previous stack source.

    The automation runtime image is used only when a task container starts, so no long-lived
    container protects it from cleanup. Keeping both the target and the currently deployed refs
    preserves automation work across a failed deployment and its backend restoration.
    """
    env = next((source for source in sources if source), {})
    def clean(value: object) -> str:
        return str(value).strip().split("@", 1)[0]

    if target_refs is None:
        target = build_stack_images("dashboard", commit, env=env)
        refs = {clean(target[key]) for key in STACK_IMAGE_ENV_VARS if key in target}
    else:
        refs = {clean(ref) for ref in target_refs if clean(ref)}
    for source in sources:
        if not source:
            continue
        refs.update(
            clean(source[key])
            for key in STACK_IMAGE_ENV_VARS
            if source.get(key, "").strip()
        )
    return sorted(refs)


def factory_image_cleanup_script(keep_refs: Iterable[str]) -> str:
    """Render a host script that removes this stack's unused sha tags, preserving live containers.

    Every image referenced by any container is kept, so current, staging, and rollback images remain
    available. ``keep_refs`` adds the pinned images for the release being deployed. ``latest`` and
    ``local`` tags are always kept because they name the fallback and locally built stacks.
    """
    keep = " ".join(sorted({ref.strip() for ref in keep_refs if ref and ref.strip()}))
    patterns = "|".join(f"ghcr.io/*/software-factory-{package}:*" for package in FACTORY_STACK_PACKAGES)
    return f"""#!/bin/sh
set -u
keep={shlex.quote(keep)}
used=' '
for cid in $(docker ps -aq 2>/dev/null); do
    iid=$(docker inspect --format '{{{{.Image}}}}' "$cid" 2>/dev/null) || continue
    [ -n "$iid" ] || continue
    used="$used$iid "
done
images=$(docker image ls --no-trunc --format '{{{{.Repository}}}}:{{{{.Tag}}}} {{{{.ID}}}}' 2>/dev/null) || images=''
removed=0
while IFS=' ' read -r ref iid; do
    [ -n "$ref" ] || continue
    case "$ref" in
        {patterns}) ;;
        *) continue ;;
    esac
    case "$ref" in
        *:latest|*:local) continue ;;
    esac
    case " $keep " in *" $ref "*) continue ;; esac
    case "$used" in *" $iid "*) continue ;; esac
    if docker image rm "$ref" >/dev/null 2>&1; then
        removed=$((removed + 1))
    fi
done <<EOF
$images
EOF
docker image prune -f >/dev/null 2>&1 || true
root=$(docker info --format '{{{{.DockerRootDir}}}}' 2>/dev/null) || root=/
avail_kb=$(df -Pk "$root" 2>/dev/null | awk 'NR==2 {{print $4}}')
echo "REMOVED=$removed"
echo "FREE_BYTES=$(( ${{avail_kb:-0}} * 1024 ))"
"""


def factory_free_space_script() -> str:
    """Renders the read-only host probe run before an image pull."""
    return """#!/bin/sh
set -u
root=$(docker info --format '{{.DockerRootDir}}' 2>/dev/null) || root=/
avail_kb=$(df -Pk "$root" 2>/dev/null | awk 'NR==2 {print $4}')
echo "FREE_BYTES=$(( ${avail_kb:-0} * 1024 ))"
"""


def parse_cleanup_output(stdout: str) -> tuple[int | None, int | None]:
    """Return (removed tags, free bytes) reported by :func:`factory_image_cleanup_script`."""
    values: dict[str, int] = {}
    for match in _OUTPUT_RE.finditer(stdout):
        values[match.group("key")] = int(match.group("value"))
    return values.get("REMOVED"), values.get("FREE_BYTES")
