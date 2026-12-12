# Isolate SeaweedFS Filer from Host Network

SeaweedFS runs in unified `server` mode with an integrated Filer backing the S3 API gateway. Because the Filer provides an unauthenticated web UI and REST API on port 8888 allowing arbitrary file upload, download, and deletion, exposing port 8888 on the host network completely bypassed per-bucket S3 IAM policies. We isolate port 8888 strictly to internal container networking, making the S3 API (port 8333) the sole external data plane interface and ensuring all object storage operations are authenticated and authorized by discrete Bucket IAM Policies.

## Amendment (2026-12-12): the shared network is not enough

Keeping the filer port off the host did not stop another container on `dbhost-network` from reaching it. Hosted Apps share that network, and Docker peers can reach every unpublished container port, so the filer, master, and volume APIs remained reachable from a Hosted App.

The production Compose project now places the unified SeaweedFS server on an internal `resource-plane-storage` network with no host port. A dedicated `s3-proxy` forwards only `seaweedfs:8333` and is the sole SeaweedFS-adjacent container on `dbhost-network`; Caddy and the published port keep their existing `resources-seaweedfs:8333` address through that proxy. The Resources web service joins both networks for its direct S3 calls. See [ADR 0194](../../../docs/adr/0194-sandbox-access-is-repository-scoped.md) decision 4.
