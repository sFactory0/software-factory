"""Read the external download registry and report broken or slow sources.

The registry is ``downloads.yaml`` at the repository root. It is deliberately
small: it names the large or fragile image/archive sources and the official
registry hosts, not every transitive package. See ``docs/agents/downloads.md``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import subprocess
import time
from typing import Callable, Iterable, Mapping
from urllib.parse import urlsplit

import httpx
import yaml

DEFAULT_MANIFEST = Path(__file__).resolve().parents[2] / "downloads.yaml"
OK = "ok"
SLOW = "slow"
BROKEN = "broken"
AUTH = "auth"
SKIPPED = "skipped"
_FAILURES = frozenset({SLOW, BROKEN, AUTH})
_HEX = re.compile(r"^[0-9a-f]{64}$")
_HEX512 = re.compile(r"^[0-9a-f]{128}$")


class DownloadManifestError(ValueError):
    """The registry is malformed or names an untrusted source."""


@dataclass(frozen=True)
class Thresholds:
    timeout_seconds: float = 10.0
    sample_seconds: float = 5.0
    sample_bytes: int = 1_048_576
    min_bytes_per_second: float = 500_000.0


@dataclass(frozen=True)
class Resource:
    id: str
    kind: str
    name: str
    url: str | None = None
    ref: str | None = None
    digest: str | None = None
    sha256: str | None = None
    sha512: str | None = None
    size_bytes: int | None = None
    used_by: tuple[str, ...] = ()
    alternatives: tuple[str, ...] = ()
    parallel_ranges: int | None = None
    notes: str = ""


@dataclass(frozen=True)
class Manifest:
    version: int
    resources: tuple[Resource, ...]
    allowed_hosts: frozenset[str]
    forbidden_hosts: frozenset[str]
    thresholds: Thresholds
    path: Path

    def resource(self, resource_id: str) -> Resource:
        for resource in self.resources:
            if resource.id == resource_id:
                return resource
        raise DownloadManifestError(f"Unknown download resource '{resource_id}'.")

    def checkable(self) -> tuple[Resource, ...]:
        return tuple(resource for resource in self.resources if resource.kind in {"archive", "image", "registry"})


@dataclass(frozen=True)
class Result:
    id: str
    kind: str
    status: str
    bytes_per_second: float | None = None
    http_status: int | None = None
    detail: str = ""


def load(path: str | Path = DEFAULT_MANIFEST) -> Manifest:
    """Load and validate one downloads registry."""
    manifest_path = Path(path)
    try:
        payload = yaml.safe_load(manifest_path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise DownloadManifestError(f"Cannot read {manifest_path}: {exc}") from exc
    if not isinstance(payload, dict) or payload.get("version") != 1:
        raise DownloadManifestError("downloads.yaml must be a version 1 mapping.")
    policy = payload.get("policy") if isinstance(payload.get("policy"), dict) else {}
    defaults = payload.get("defaults") if isinstance(payload.get("defaults"), dict) else {}
    allowed = frozenset(str(host).strip().casefold() for host in policy.get("allowed_hosts", []))
    forbidden = frozenset(str(host).strip().casefold() for host in policy.get("forbidden_hosts", []))
    if not allowed:
        raise DownloadManifestError("downloads.yaml needs policy.allowed_hosts.")
    thresholds = Thresholds(
        timeout_seconds=float(defaults.get("timeout_seconds", 10)),
        sample_seconds=float(defaults.get("sample_seconds", 5)),
        sample_bytes=int(defaults.get("sample_bytes", 1_048_576)),
        min_bytes_per_second=float(defaults.get("min_bytes_per_second", 500_000)),
    )
    resources = [_resource(item) for item in payload.get("resources", [])]
    for item in payload.get("registries", []):
        resources.append(
            Resource(
                id=str(item["id"]),
                kind="registry",
                name=str(item.get("name") or item["id"]),
                url=f"https://{str(item['host']).strip().rstrip('/')}/",
                used_by=tuple(item.get("used_by", ())),
            )
        )
    manifest = Manifest(1, tuple(resources), allowed, forbidden, thresholds, manifest_path)
    _validate(manifest)
    return manifest


def _resource(item: Mapping) -> Resource:
    if not isinstance(item, Mapping):
        raise DownloadManifestError("Every downloads resource must be a mapping.")
    try:
        resource_id = str(item["id"]).strip()
        kind = str(item["kind"]).strip()
    except KeyError as exc:
        raise DownloadManifestError(f"A downloads resource is missing {exc.args[0]}.") from exc
    if not resource_id:
        raise DownloadManifestError("A downloads resource has an empty id.")
    return Resource(
        id=resource_id,
        kind=kind,
        name=str(item.get("name") or resource_id),
        url=_optional_text(item.get("url")),
        ref=_optional_text(item.get("ref")),
        digest=_optional_text(item.get("digest")),
        sha256=_optional_text(item.get("sha256")),
        sha512=_optional_text(item.get("sha512")),
        size_bytes=_optional_int(item.get("size_bytes")),
        used_by=tuple(item.get("used_by", ())),
        alternatives=tuple(item.get("alternatives", ())),
        parallel_ranges=_optional_int(item.get("parallel_ranges")),
        notes=str(item.get("notes") or "").strip(),
    )


def _optional_text(value) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text or None


def _optional_int(value) -> int | None:
    return int(value) if value is not None else None


def _validate(manifest: Manifest) -> None:
    if not manifest.resources:
        raise DownloadManifestError("downloads.yaml has no resources.")
    ids = set()
    for resource in manifest.resources:
        if resource.id in ids:
            raise DownloadManifestError(f"Duplicate downloads resource '{resource.id}'.")
        ids.add(resource.id)
        if resource.kind not in {"archive", "image", "registry"}:
            raise DownloadManifestError(f"Unknown kind '{resource.kind}' for '{resource.id}'.")
        if resource.size_bytes is not None and resource.size_bytes <= 0:
            raise DownloadManifestError(f"'{resource.id}' has a non-positive size_bytes.")
        if resource.kind == "archive":
            _require_https_url(resource, manifest)
            if not (resource.sha256 or resource.sha512):
                raise DownloadManifestError(f"Archive '{resource.id}' needs sha256 or sha512.")
            if resource.sha256 and not _HEX.fullmatch(resource.sha256):
                raise DownloadManifestError(f"Archive '{resource.id}' has an invalid sha256.")
            if resource.sha512 and not _HEX512.fullmatch(resource.sha512):
                raise DownloadManifestError(f"Archive '{resource.id}' has an invalid sha512.")
        elif resource.kind == "image":
            if not resource.ref:
                raise DownloadManifestError(f"Image '{resource.id}' needs ref.")
            _check_host(_ref_host(resource.ref), resource.id, manifest)
            if resource.digest and not re.fullmatch(r"sha256:[0-9a-f]{64}", resource.digest):
                raise DownloadManifestError(f"Image '{resource.id}' has an invalid digest.")
        else:
            _require_https_url(resource, manifest)
        for alternative in resource.alternatives:
            if not any(item.id == alternative for item in manifest.resources):
                raise DownloadManifestError(f"'{resource.id}' names unknown alternative '{alternative}'.")


def _require_https_url(resource: Resource, manifest: Manifest) -> None:
    if not resource.url or urlsplit(resource.url).scheme != "https":
        raise DownloadManifestError(f"'{resource.id}' needs an https url.")
    _check_host(urlsplit(resource.url).hostname or "", resource.id, manifest)


def _check_host(host: str, resource_id: str, manifest: Manifest) -> None:
    normalized = host.casefold()
    if not normalized:
        raise DownloadManifestError(f"'{resource_id}' has no host.")
    if any(normalized == blocked or normalized.endswith("." + blocked) for blocked in manifest.forbidden_hosts):
        raise DownloadManifestError(f"'{resource_id}' uses forbidden host '{host}'.")
    if normalized not in manifest.allowed_hosts:
        raise DownloadManifestError(f"'{resource_id}' uses unlisted host '{host}'.")


def _ref_host(ref: str) -> str:
    first = ref.split("/", 1)[0].casefold()
    if "/" not in ref or ("." not in first and ":" not in first and first != "localhost"):
        return "docker.io"
    return first


def check(
    manifest: Manifest,
    *,
    ids: Iterable[str] | None = None,
    client: httpx.Client | None = None,
    docker: Callable[..., subprocess.CompletedProcess] | None = None,
    thresholds: Thresholds | None = None,
) -> list[Result]:
    """Probe the requested resources or all of them; never download a full archive."""
    selected = [manifest.resource(item) for item in ids] if ids else list(manifest.checkable())
    limits = thresholds or manifest.thresholds
    own_client = client is None
    http = client or httpx.Client(follow_redirects=True, timeout=limits.timeout_seconds)
    try:
        return [_check_one(item, manifest, http, docker, limits) for item in selected]
    finally:
        if own_client:
            http.close()


def _check_one(
    resource: Resource,
    manifest: Manifest,
    client: httpx.Client,
    docker: Callable[..., subprocess.CompletedProcess] | None,
    thresholds: Thresholds,
) -> Result:
    if resource.kind == "archive":
        return _probe_archive(resource, manifest, client, thresholds)
    if resource.kind == "image":
        return _probe_image(resource, docker, thresholds)
    return _probe_registry(resource, client, thresholds)


def _probe_archive(resource: Resource, manifest: Manifest, client: httpx.Client, thresholds: Thresholds) -> Result:
    assert resource.url
    started = time.monotonic()
    total = 0
    try:
        with client.stream(
            "GET",
            resource.url,
            # Identity encoding: Content-Range then reports the file's own size, which is what size_bytes records.
            headers={"Range": f"bytes=0-{thresholds.sample_bytes - 1}", "Accept-Encoding": "identity"},
            timeout=thresholds.timeout_seconds,
        ) as response:
            http_status = response.status_code
            if http_status in (401, 403):
                return Result(resource.id, resource.kind, AUTH, http_status=http_status, detail="credentials required")
            if http_status >= 400:
                return Result(resource.id, resource.kind, BROKEN, http_status=http_status, detail="source did not answer with content")
            host = (response.url.host or "").casefold()
            try:
                _check_host(host, resource.id, manifest)
            except DownloadManifestError as exc:
                return Result(resource.id, resource.kind, BROKEN, http_status=http_status, detail=str(exc))
            expected = _total_size(response)
            if resource.size_bytes and expected is not None and expected != resource.size_bytes:
                return Result(
                    resource.id, resource.kind, BROKEN, http_status=http_status,
                    detail=f"size is {expected} bytes, expected {resource.size_bytes}",
                )
            for chunk in response.iter_raw():
                total += len(chunk)
                if total >= thresholds.sample_bytes or time.monotonic() - started >= thresholds.sample_seconds:
                    break
    except (httpx.HTTPError, OSError) as exc:
        return Result(resource.id, resource.kind, BROKEN, detail=f"{type(exc).__name__}: {exc}"[:400])
    elapsed = max(time.monotonic() - started, 0.001)
    speed = total / elapsed
    if total == 0:
        return Result(resource.id, resource.kind, BROKEN, bytes_per_second=speed, detail="source returned no bytes")
    outcome = SLOW if speed < thresholds.min_bytes_per_second else OK
    detail = f"{_speed(speed)}; minimum is {_speed(thresholds.min_bytes_per_second)}"
    return Result(resource.id, resource.kind, outcome, bytes_per_second=speed, http_status=http_status, detail=detail)


def _total_size(response: httpx.Response) -> int | None:
    content_range = response.headers.get("content-range", "")
    match = re.search(r"/(\d+)\s*$", content_range)
    if match:
        return int(match.group(1))
    length = response.headers.get("content-length")
    if length and response.status_code == 200:
        try:
            return int(length)
        except ValueError:
            return None
    return None


def _probe_image(
    resource: Resource,
    docker: Callable[..., subprocess.CompletedProcess] | None,
    thresholds: Thresholds,
) -> Result:
    run = docker or _docker_run
    started = time.monotonic()
    try:
        completed = run(["manifest", "inspect", resource.ref], timeout=thresholds.timeout_seconds)
    except FileNotFoundError:
        return Result(resource.id, resource.kind, SKIPPED, detail="docker is not installed")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return Result(resource.id, resource.kind, BROKEN, detail=f"{type(exc).__name__}: {exc}"[:400])
    elapsed = time.monotonic() - started
    if completed.returncode == 0:
        return Result(resource.id, resource.kind, OK, detail=f"manifest reachable in {elapsed:.2f}s")
    error = str(getattr(completed, "stderr", "") or getattr(completed, "stdout", "")).strip()
    lower = error.casefold()
    if "unauthorized" in lower or "denied" in lower or "401" in lower:
        return Result(resource.id, resource.kind, AUTH, detail="credentials required")
    return Result(resource.id, resource.kind, BROKEN, detail=(error or "manifest could not be read")[:400])


def _docker_run(args: list[str], *, timeout: float) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout, check=False)


def _probe_registry(resource: Resource, client: httpx.Client, thresholds: Thresholds) -> Result:
    assert resource.url
    started = time.monotonic()
    try:
        response = client.get(resource.url, timeout=thresholds.timeout_seconds)
    except (httpx.HTTPError, OSError) as exc:
        return Result(resource.id, resource.kind, BROKEN, detail=f"{type(exc).__name__}: {exc}"[:400])
    elapsed = time.monotonic() - started
    if response.status_code >= 500:
        return Result(resource.id, resource.kind, BROKEN, http_status=response.status_code, detail="registry returned a server error")
    return Result(resource.id, resource.kind, OK, http_status=response.status_code, detail=f"reachable in {elapsed:.2f}s")


def _speed(value: float | None) -> str:
    if value is None:
        return "-"
    return f"{value / 1000:.1f} KB/s"


def format_report(results: Iterable[Result]) -> str:
    rows = list(results)
    lines = [f"{'id':32} {'kind':8} {'status':8} {'speed':12} {'http':5} detail"]
    lines.append("-" * 110)
    for result in rows:
        lines.append(
            f"{result.id[:32]:32} {result.kind:8} {result.status:8} "
            f"{_speed(result.bytes_per_second):12} {str(result.http_status or '-'):5} {result.detail[:80]}"
        )
    failures = [result for result in rows if result.status in _FAILURES]
    if failures:
        lines.append("")
        lines.append(f"{len(failures)} slow, broken, or unauthenticated source(s). Report this to the operator.")
    return "\n".join(lines)


def results_payload(results: Iterable[Result]) -> list[dict]:
    return [
        {
            "id": result.id,
            "kind": result.kind,
            "status": result.status,
            "bytes_per_second": result.bytes_per_second,
            "http_status": result.http_status,
            "detail": result.detail,
        }
        for result in results
    ]


def failed(results: Iterable[Result]) -> bool:
    return any(result.status in _FAILURES for result in results)
