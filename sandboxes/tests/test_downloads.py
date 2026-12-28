from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import subprocess

import httpx
import pytest

from sandbox.downloads import (
    AUTH,
    BROKEN,
    OK,
    DEFAULT_MANIFEST,
    DownloadManifestError,
    Manifest,
    Result,
    SLOW,
    Thresholds,
    check,
    failed,
    format_report,
    load,
)


def _manifest_with(resource, **changes) -> Manifest:
    base = load(DEFAULT_MANIFEST)
    return replace(base, resources=(resource,), **changes)


def _archive_resource():
    return replace(load(DEFAULT_MANIFEST).resource("t3-runtime"), size_bytes=1024)


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)


def test_the_real_registry_is_valid_and_lists_the_known_bottlenecks():
    manifest = load(DEFAULT_MANIFEST)
    ids = {resource.id for resource in manifest.resources}
    assert {"t3-runtime", "gh-cli", "openshell-cli", "openshell-gateway-image"} <= ids
    assert manifest.resource("openshell-gateway-archive").alternatives == ("openshell-gateway-image",)
    assert manifest.resource("openshell-gateway-image").digest.startswith("sha256:")
    for resource in manifest.resources:
        if resource.kind == "archive":
            assert resource.sha256 or resource.sha512


def test_the_gh_cli_resource_agrees_with_the_image_manifest_pin():
    from shared.image._versions import GH_SHA256, GH_TAR_URL

    resource = load(DEFAULT_MANIFEST).resource("gh-cli")
    assert resource.kind == "archive"
    assert resource.url == GH_TAR_URL
    assert resource.sha256 == GH_SHA256
    assert resource.size_bytes == 14_770_812
    assert set(resource.used_by) == {"sandbox-image", "openshell-image"}


def test_the_sops_and_opencode_resources_agree_with_the_image_manifest_pins():
    from shared.image._versions import OPENCODE_SHA512, OPENCODE_TARBALL_URL, SOPS_SHA256, SOPS_URL

    manifest = load(DEFAULT_MANIFEST)
    sops = manifest.resource("sops-cli")
    assert (sops.kind, sops.url, sops.sha256) == ("archive", SOPS_URL, SOPS_SHA256)
    assert sops.size_bytes == 52_121_762
    opencode = manifest.resource("opencode-cli")
    assert (opencode.kind, opencode.url, opencode.sha512) == ("archive", OPENCODE_TARBALL_URL, OPENCODE_SHA512)
    assert opencode.size_bytes == 129_175_655
    assert {"sandbox-image", "factory-backend"} <= set(opencode.used_by)


def test_a_forbidden_mirror_is_rejected(tmp_path):
    path = tmp_path / "downloads.yaml"
    path.write_text(
        """
version: 1
policy:
  allowed_hosts: [github.com]
  forbidden_hosts: [gh-proxy.com]
defaults: {}
resources:
  - id: bad
    kind: archive
    url: https://gh-proxy.com/https://github.com/example/file
    sha256: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
""",
        encoding="utf-8",
    )
    with pytest.raises(DownloadManifestError, match="forbidden host"):
        load(path)


def test_an_unknown_alternative_is_rejected(tmp_path):
    path = tmp_path / "downloads.yaml"
    path.write_text(
        """
version: 1
policy:
  allowed_hosts: [github.com]
  forbidden_hosts: []
defaults: {}
resources:
  - id: bad
    kind: archive
    url: https://github.com/example/file
    sha256: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
    alternatives: [missing]
""",
        encoding="utf-8",
    )
    with pytest.raises(DownloadManifestError, match="unknown alternative"):
        load(path)


def test_an_archive_probe_reports_ok_slow_broken_and_auth():
    resource = _archive_resource()
    manifest = _manifest_with(resource)
    limits = Thresholds(timeout_seconds=1, sample_seconds=1, sample_bytes=1024, min_bytes_per_second=1)

    def handler(request):
        return httpx.Response(
            206,
            stream=httpx.ByteStream(b"x" * 1024),
            headers={"content-range": "bytes 0-1023/1024", "content-length": "1024"},
        )

    with _client(handler) as client:
        assert check(manifest, ids=[resource.id], client=client, thresholds=limits)[0].status != BROKEN
        assert check(
            manifest, ids=[resource.id], client=client, thresholds=replace(limits, min_bytes_per_second=10**12)
        )[0].status == SLOW

    with _client(lambda request: httpx.Response(404)) as client:
        assert check(manifest, ids=[resource.id], client=client, thresholds=limits)[0].status == BROKEN
    with _client(lambda request: httpx.Response(401)) as client:
        assert check(manifest, ids=[resource.id], client=client, thresholds=limits)[0].status == AUTH


def test_an_archive_probe_asks_for_identity_encoding_so_the_size_is_the_file_size():
    resource = _archive_resource()
    manifest = _manifest_with(resource)
    limits = Thresholds(timeout_seconds=1, sample_seconds=1, sample_bytes=1024, min_bytes_per_second=1)
    sent = []

    def handler(request):
        sent.append(request.headers)
        return httpx.Response(
            206,
            stream=httpx.ByteStream(b"x" * 1024),
            headers={"content-range": "bytes 0-1023/1024", "content-length": "1024"},
        )

    with _client(handler) as client:
        assert check(manifest, ids=[resource.id], client=client, thresholds=limits)[0].status == OK
    assert sent[0]["accept-encoding"] == "identity"
    assert sent[0]["range"] == "bytes=0-1023"


def test_an_archive_probe_flags_a_content_range_total_that_is_not_the_recorded_size():
    resource = _archive_resource()
    manifest = _manifest_with(resource)
    limits = Thresholds(timeout_seconds=1, sample_seconds=1, sample_bytes=1024, min_bytes_per_second=1)

    def handler(request):
        # A gzip-encoded representation reports its encoded length in Content-Range; size_bytes is the file's own.
        return httpx.Response(206, stream=httpx.ByteStream(b"x" * 1024), headers={"content-range": "bytes 0-1023/999"})

    with _client(handler) as client:
        result = check(manifest, ids=[resource.id], client=client, thresholds=limits)[0]
    assert result.status == BROKEN
    assert "size is 999 bytes" in result.detail


def test_an_image_probe_uses_docker_manifest_inspect():
    resource = load(DEFAULT_MANIFEST).resource("openshell-gateway-image")
    manifest = _manifest_with(resource)

    def ok(args, *, timeout):
        return subprocess.CompletedProcess(["docker", *args], 0, "{}", "")

    def denied(args, *, timeout):
        return subprocess.CompletedProcess(["docker", *args], 1, "", "unauthorized: authentication required")

    def missing(args, *, timeout):
        return subprocess.CompletedProcess(["docker", *args], 1, "", "manifest unknown")

    assert check(manifest, ids=[resource.id], docker=ok)[0].status != BROKEN
    assert check(manifest, ids=[resource.id], docker=denied)[0].status == AUTH
    assert check(manifest, ids=[resource.id], docker=missing)[0].status == BROKEN


def test_a_registry_probe_accepts_an_authentication_challenge_as_reachable():
    resource = load(DEFAULT_MANIFEST).resource("docker-hub")
    manifest = _manifest_with(resource)
    with _client(lambda request: httpx.Response(401)) as client:
        result = check(manifest, ids=[resource.id], client=client)[0]
    assert result.status != BROKEN
    assert result.http_status == 401


def test_the_report_calls_out_slow_or_broken_sources():
    results = [
        Result("fast", "archive", "ok", bytes_per_second=10_000_000, detail="fine"),
        Result("slow", "archive", SLOW, bytes_per_second=10_000, detail="slow"),
        Result("broken", "archive", BROKEN, http_status=404, detail="missing"),
    ]
    report = format_report(results)
    assert "slow" in report
    assert "Report this to the operator" in report
    assert failed(results)
    assert not failed([results[0]])
