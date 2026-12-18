"""Input-addressed deployment artifacts computed from a pinned checkout (ADR 0215 amendment).

The module is intentionally usable with only the Python standard library for service images, so a GitHub Actions
checkout can run it before installing the package. Environment fingerprints delegate to the pinned checkout's shared
image module and are imported lazily.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from typing import Any

_SKIP_PARTS = frozenset({
    ".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", "node_modules",
    ".next", ".expo", ".venv", "venv", "coverage", ".coverage",
})
_SKIP_SUFFIXES = (".pyc", ".pyo")


@dataclass(frozen=True)
class ComponentSpec:
    name: str
    package: str
    kind: str
    env_var: str | None
    context: str
    dockerfile: str | None
    target: str | None
    inputs: tuple[str, ...]
    layers: tuple[str, ...] = ()


_BACKEND_INPUTS = ("pyproject.toml", "readme.md", "sandboxes")
_DASHBOARD_INPUTS = ("dashboard",)
_DEPLOYER_INPUTS = ("dashboard-deployer",)
_RESOURCE_INPUTS = ("resource-plane",)
_TESTING_INPUTS = (
    "pyproject.toml", "sandboxes", "scripts", "dashboard/package.json",
    "dashboard/pnpm-lock.yaml", "dashboard/pnpm-workspace.yaml", "dashboard/tsconfig.json",
    "dashboard/packages", "dashboard/apps/web",
)
_AUTOMATION_INPUTS = (
    "sandboxes/automation-runtime/Dockerfile",
    "sandboxes/automation-runtime/Dockerfile.dockerignore",
    "sandboxes/automation-runtime/control.mjs",
    "sandboxes/automation-runtime/verification",
    "sandboxes/shared/repo_bootstrap.py",
)

COMPONENTS: tuple[ComponentSpec, ...] = (
    ComponentSpec("factory-backend", "software-factory-factory-backend", "image", "FACTORY_BACKEND_IMAGE",
                  ".", "sandboxes/Dockerfile", "api", _BACKEND_INPUTS),
    ComponentSpec("automation-worker", "software-factory-automation-worker", "image",
                  "FACTORY_AUTOMATION_WORKER_IMAGE", ".", "sandboxes/Dockerfile", "automation-worker", _BACKEND_INPUTS),
    ComponentSpec("automation-runtime", "software-factory-automation-runtime", "image",
                  "FACTORY_AUTOMATION_BASE_IMAGE", ".", "sandboxes/automation-runtime/Dockerfile", "runtime",
                  _AUTOMATION_INPUTS),
    ComponentSpec("t3-host", "software-factory-t3-host", "image", "T3_HOST_IMAGE",
                  ".", "sandboxes/Dockerfile", "t3-host", _BACKEND_INPUTS),
    ComponentSpec("testing-runner", "software-factory-testing-runner", "image", "FACTORY_TESTING_WORKER_IMAGE",
                  ".", "sandboxes/testing-runner/Dockerfile", "", _TESTING_INPUTS),
    ComponentSpec("dashboard-web", "software-factory-dashboard-web", "image", "DASHBOARD_WEB_IMAGE",
                  "dashboard", "dashboard/Dockerfile", "runner", _DASHBOARD_INPUTS),
    ComponentSpec("deployer-web", "software-factory-deployer-web", "image", "DEPLOYER_WEB_IMAGE",
                  "dashboard-deployer", "dashboard-deployer/Dockerfile", "runner", _DEPLOYER_INPUTS),
    ComponentSpec("deployment-backend-api", "software-factory-deployment-backend-api", "image",
                  "DEPLOYMENT_BACKEND_API_IMAGE", ".", "deployment-backend/Dockerfile", "api", _BACKEND_INPUTS),
    ComponentSpec("deployment-backend-worker", "software-factory-deployment-backend-worker", "image",
                  "DEPLOYMENT_BACKEND_WORKER_IMAGE", ".", "deployment-backend/Dockerfile", "worker", _BACKEND_INPUTS),
    ComponentSpec("resources-web", "software-factory-resources-web", "image", "RESOURCES_WEB_IMAGE",
                  "resource-plane", "resource-plane/Dockerfile", "runner", _RESOURCE_INPUTS),
    ComponentSpec("environment-default", "software-factory-environment", "environment", None, ".", None, None, ()),
    ComponentSpec("environment-modal", "software-factory-environment", "environment", None, ".", None, None, ()),
)

COMPONENTS_BY_NAME = {item.name: item for item in COMPONENTS}
ENVIRONMENT_COMPONENTS = ("environment-default", "environment-modal")
CORE_FACTORY_STACK_COMPONENTS = (
    "factory-backend", "automation-worker", "automation-runtime", "dashboard-web",
    "environment-default", "environment-modal",
)
CORE_DEPLOYMENT_STACK_COMPONENTS = (
    "deployment-backend-api", "deployment-backend-worker", "deployer-web",
)
MARKERS = {
    "factory-backend": "FACTORY_BACKEND_FINGERPRINT",
    "factory-dashboard-web": "FACTORY_DASHBOARD_WEB_FINGERPRINT",
    "deployment-dashboard-fallback": "FACTORY_DEPLOYER_WEB_FINGERPRINT",
    "deployment-backend": "DEPLOYMENT_BACKEND_FINGERPRINT",
    "vercel-dashboard": "FACTORY_DASHBOARD_VERCEL_FINGERPRINT",
    "vercel-deployer": "FACTORY_DEPLOYER_VERCEL_FINGERPRINT",
}


CORE_FACTORY_STACK_GROUPS = ("factory-backend", "factory-dashboard-web", "vercel-dashboard")
CORE_DEPLOYMENT_STACK_GROUPS = (
    "deployment-backend", "deployment-dashboard-fallback", "vercel-deployer",
)


def stack_plan(plan: dict[str, Any], components: tuple[str, ...], groups: tuple[str, ...]) -> dict[str, Any]:
    """The plan narrowed to one declared stack, for artifact resolution and image builds."""
    planned = plan.get("components") if isinstance(plan.get("components"), dict) else {}
    planned_groups = plan.get("groups") if isinstance(plan.get("groups"), dict) else {}
    planned_markers = plan.get("markers") if isinstance(plan.get("markers"), dict) else {}
    marker_names = {MARKERS[name] for name in groups if name in MARKERS}
    narrowed = dict(plan)
    narrowed["components"] = {name: planned[name] for name in components if name in planned}
    narrowed["groups"] = {name: planned_groups[name] for name in groups if name in planned_groups}
    narrowed["markers"] = {
        key: value for key, value in planned_markers.items() if key in marker_names
    }
    return narrowed


def core_factory_plan(plan: dict[str, Any]) -> dict[str, Any]:
    return stack_plan(plan, CORE_FACTORY_STACK_COMPONENTS, CORE_FACTORY_STACK_GROUPS)


def core_deployment_plan(plan: dict[str, Any]) -> dict[str, Any]:
    return stack_plan(plan, CORE_DEPLOYMENT_STACK_COMPONENTS, CORE_DEPLOYMENT_STACK_GROUPS)


def _git_head(root: Path) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True,
            timeout=30, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def _skip(relative: Path) -> bool:
    if any(part in _SKIP_PARTS for part in relative.parts):
        return True
    return relative.suffix in _SKIP_SUFFIXES


def _context_files(root: Path, directory: str) -> list[tuple[str, Path]]:
    base = root / directory
    if not base.is_dir():
        return []
    files: list[tuple[str, Path]] = []
    for path in sorted(base.rglob("*")):
        relative = path.relative_to(base)
        if not path.is_file() or _skip(relative):
            continue
        if path.name == ".env" or path.name.startswith(".env.") and path.name != ".env.example":
            continue
        files.append((path.relative_to(root).as_posix(), path))
    return files


def _input_files(root: Path, spec: ComponentSpec) -> list[tuple[str, Path]]:
    files: dict[str, Path] = {}

    def add(path_or_rel: str) -> None:
        candidate = root / path_or_rel
        if candidate.is_file():
            files[path_or_rel] = candidate
        elif candidate.is_dir():
            for rel, path in _context_files(root, path_or_rel):
                files[rel] = path

    if spec.inputs:
        for item in spec.inputs:
            add(item)
    elif spec.context:
        for rel, path in _context_files(root, spec.context):
            files[rel] = path
    if spec.dockerfile:
        dockerfile = root / spec.dockerfile
        if dockerfile.is_file():
            files[spec.dockerfile] = dockerfile
        dockerignore = dockerfile.with_name(dockerfile.name + ".dockerignore")
        if dockerignore.is_file():
            files[dockerignore.relative_to(root).as_posix()] = dockerignore
        root_ignore = root / ".dockerignore"
        if root_ignore.is_file():
            files[".dockerignore"] = root_ignore
    return sorted(files.items())


def image_fingerprint(root: Path, component: str) -> str:
    spec = COMPONENTS_BY_NAME.get(component)
    if spec is None or spec.kind != "image":
        raise ValueError(f"Unknown image component: {component}")
    digest = hashlib.sha256()
    digest.update(f"artifact-v1\0{spec.name}\0{spec.context}\0{spec.dockerfile}\0{spec.target}\n".encode())
    for rel, path in _input_files(root, spec):
        mode = "x" if path.stat().st_mode & 0o111 else "-"
        content = hashlib.sha256(path.read_bytes()).hexdigest()
        digest.update(f"{rel}\0{mode}\0{content}\n".encode())
    return digest.hexdigest()


def environment_details(root: Path, component: str, *, owner: str | None = None) -> tuple[str, str, str]:
    from shared.image._dockerfile import (
        DEFAULT_LAYERS, MODAL_ENVIRONMENT_LAYERS, checkout_context_sources, environment_fingerprint,
        published_repository, resolve_owner,
    )

    layers = DEFAULT_LAYERS if component == "environment-default" else MODAL_ENVIRONMENT_LAYERS
    if component not in ENVIRONMENT_COMPONENTS:
        raise ValueError(f"Unknown environment component: {component}")
    sources = checkout_context_sources(root)
    fingerprint = environment_fingerprint(layers=layers, sources=sources)
    return fingerprint, f"env-{fingerprint}", published_repository(owner or resolve_owner())


def package_reference(owner: str, repo: str, package: str, tag: str) -> str:
    del repo
    return f"ghcr.io/{owner.strip().lower()}/{package.strip().lower()}:{tag}"


def _group_fingerprint(root: Path, components: dict[str, dict[str, Any]], names: tuple[str, ...],
                       files: tuple[str, ...]) -> str:
    digest = hashlib.sha256()
    digest.update(b"group-v1\0")
    for name in names:
        digest.update(f"component\0{name}\0{components[name]['fingerprint']}\n".encode())
    for rel in files:
        path = root / rel
        content = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "missing"
        digest.update(f"file\0{rel}\0{content}\n".encode())
    return digest.hexdigest()


def artifact_plan(
    root: Path, *, owner: str = "YoungMahesh", repo: str = "software-factory", dockerhub_owner: str | None = None
) -> dict[str, Any]:
    root = Path(root).resolve()
    components: dict[str, dict[str, Any]] = {}
    for spec in COMPONENTS:
        if spec.kind == "environment":
            fingerprint, tag, repository = environment_details(root, spec.name, owner=dockerhub_owner)
            reference = f"{repository}:{tag}"
            inputs: list[str] = []
        else:
            fingerprint = image_fingerprint(root, spec.name)
            tag = f"input-{fingerprint}"
            reference = package_reference(owner, repo, spec.package, tag)
            inputs = [rel for rel, _ in _input_files(root, spec)]
        components[spec.name] = {
            "name": spec.name,
            "kind": spec.kind,
            "package": spec.package,
            "env_var": spec.env_var,
            "fingerprint": fingerprint,
            "tag": tag,
            "reference": reference,
            "context": spec.context,
            "dockerfile": spec.dockerfile,
            "target": spec.target,
            "inputs": inputs,
        }
    groups = {
        "factory-backend": _group_fingerprint(
            root, components, ("factory-backend", "automation-worker", "automation-runtime"),
            ("dashboard/docker-compose.prod.yml", "dashboard/deploy.sh"),
        ),
        "factory-dashboard-web": _group_fingerprint(
            root, components, ("dashboard-web",),
            ("dashboard/docker-compose.prod.yml", "dashboard/deploy.sh"),
        ),
        "deployment-dashboard-fallback": _group_fingerprint(
            root, components, ("deployer-web",),
            ("dashboard-deployer/docker-compose.prod.yml", "dashboard-deployer/deploy.sh"),
        ),
        "deployment-backend": _group_fingerprint(
            root, components, ("deployment-backend-api", "deployment-backend-worker"),
            ("deployment-backend/compose.yml", "deployment-backend/upgrade.sh"),
        ),
        "vercel-dashboard": components["dashboard-web"]["fingerprint"],
        "vercel-deployer": components["deployer-web"]["fingerprint"],
    }
    return {
        "version": 1,
        "root": str(root),
        "owner": owner,
        "repo": repo,
        "commit": _git_head(root),
        "components": components,
        "groups": groups,
        "markers": {MARKERS[group]: value for group, value in groups.items()},
    }


def plan_from_checkout(
    root: Path, *, owner: str, repo: str, dockerhub_owner: str | None = None
) -> dict[str, Any]:
    """Runs the pinned checkout's own artifact renderer in a subprocess, never the caller's modules."""
    root = Path(root).resolve()
    script = (
        "import json, sys\n"
        "from pathlib import Path\n"
        "from sandbox.deployments._artifacts import artifact_plan\n"
        "print(json.dumps(artifact_plan(Path(sys.argv[1]), owner=sys.argv[2], repo=sys.argv[3], "
        "dockerhub_owner=sys.argv[4] or None), sort_keys=True))\n"
    )
    env = dict(**__import__("os").environ)
    sandboxes = str(root / "sandboxes")
    env["PYTHONPATH"] = sandboxes + (__import__("os").pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    result = subprocess.run(
        [sys.executable, "-c", script, str(root), owner, repo, dockerhub_owner or ""],
        cwd=root, env=env, capture_output=True, text=True, timeout=180, check=False,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        raise RuntimeError(
            "Pinned checkout could not produce its artifact plan: " + (detail[-1] if detail else "unknown error")
        )
    try:
        return json.loads(result.stdout)
    except ValueError as exc:
        raise RuntimeError("Pinned checkout returned an unreadable artifact plan.") from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sandbox.deployments._artifacts")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "tag", "fingerprint"):
        command = sub.add_parser(name)
        command.add_argument("--root", default=".")
        if name == "plan":
            command.add_argument("--owner", default="YoungMahesh")
            command.add_argument("--repo", default="software-factory")
            command.add_argument("--dockerhub-owner", default=None)
        else:
            command.add_argument("--component", required=True)
    args = parser.parse_args(argv)
    root = Path(args.root)
    if args.command == "plan":
        print(json.dumps(artifact_plan(
            root, owner=args.owner, repo=args.repo, dockerhub_owner=args.dockerhub_owner
        ), sort_keys=True))
        return 0
    if args.component in ENVIRONMENT_COMPONENTS:
        fingerprint, tag, _ = environment_details(root, args.component)
        print(tag if args.command == "tag" else fingerprint)
        return 0
    fingerprint = image_fingerprint(root, args.component)
    print(f"input-{fingerprint}" if args.command == "tag" else fingerprint)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
