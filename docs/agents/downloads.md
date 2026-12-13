# External downloads

`downloads.yaml` at the repository root is the registry of image and archive
sources the factory may use. It exists so an agent does not rediscover a slow
or broken source on every task, and so a slow source is reported to the
operator instead of being quietly replaced with an untrusted mirror.

## Before a large download

Read the registry and probe the source first:

```bash
python sandboxes/scripts/check_downloads.py --id t3-runtime
python sandboxes/scripts/check_downloads.py --id openshell-cli --id openshell-gateway-image
python sandboxes/scripts/check_downloads.py --all --json
```

The checker samples at most 1 MiB or 5 seconds of each archive, so it does not
download a full image or tarball. Image checks use `docker manifest inspect`
and report reachability, not a full pull. Add `--skip-images` on a machine
without Docker.

Statuses:

- `ok`: the source answered and the sample met the configured minimum speed.
- `slow`: the sample was below `min_bytes_per_second` (default 500 KB/s).
- `broken`: HTTP error, timeout, size mismatch, missing content, or a redirect
  to a host outside the registry.
- `auth`: the source requires credentials that are not available.
- `skipped`: Docker is not installed, so an image manifest could not be checked.

Exit status is `0` when every checked source is `ok` or `skipped`, `1` for a
`slow`, `broken`, or `auth` source, and `2` for a malformed registry.

## What to do with a slow or broken source

Report it to the operator. Include the resource id, measured speed, HTTP
status, and detail from the checker. Do not use an untrusted mirror or proxy
such as `gh-proxy.com`; the registry rejects those hosts.

Use the listed `alternatives` when one exists. For example, the OpenShell
gateway and Docker driver are both inside the official
`quay.io/ai-openshell/gateway:0.1.12` image. Pull and extract from that image
instead of downloading the slower GitHub release archives. The CLI is not in
the image and must come from its official release URL; the registry records
`parallel_ranges: 8`, which means official HTTP range requests may be used and
the published SHA-256 must be checked.

A Factory Host download cache is also a trusted source. When one is available,
add it to `downloads.yaml` and verify the same published checksum.

The OpenShell environment image is built in GitHub Actions by the OpenShell
Environment Image workflow, which downloads the T3 runtime archive from its
official URL and verifies the checksum (ADR 0201). A Trusted Device pulls the
published image and downloads nothing. When the checker reports `t3-runtime` as
slow, run that workflow when GitHub is fast, or for a local build use parallel
range requests against the official URL, never a mirror.

## Adding a resource

1. Add an entry under `resources` with a unique `id`, `kind`, `name`, and the
   official `url` or image `ref`.
2. Include `sha256` or `sha512` for an archive, or a `digest` for an image when
   the tag is mutable.
3. Add `used_by`, `notes`, and `alternatives` where they help the next agent.
4. Put the host in `policy.allowed_hosts` only if it is an official release or
   registry host. Never add a mirror or proxy host.
5. Run `pytest sandboxes/tests/test_downloads.py` and the checker for the new
   id. A bad entry must fail loudly rather than be discovered during a build.
