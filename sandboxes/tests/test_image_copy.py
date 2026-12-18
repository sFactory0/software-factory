"""Copying a published image between registries by digest: the manifest and every layer arrive unchanged (ADR 0210)."""

from __future__ import annotations

import base64
import hashlib
import json
import re

import httpx
import pytest

from shared.image import _copy
from shared.image._copy import CopyError

REPO = "example-owner/software-factory-environment"
TAG = "env-0123"
HUB_SESSION = "hub-session"


def _digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _jwt(claims: dict) -> str:
    encode = lambda value: base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()
    return f"{encode({'alg': 'none'})}.{encode(claims)}."


def _manifest(layers: list[bytes]) -> tuple[bytes, str]:
    config = b'{"architecture":"amd64"}'
    document = {
        "schemaVersion": 2,
        "mediaType": "application/vnd.oci.image.manifest.v1+json",
        "config": {"mediaType": "application/vnd.oci.image.config.v1+json", "digest": _digest(config), "size": len(config)},
        "layers": [
            {"mediaType": "application/vnd.oci.image.layer.v1.tar+gzip", "digest": _digest(layer), "size": len(layer)}
            for layer in layers
        ],
    }
    body = json.dumps(document).encode()
    return body, _digest(body)


class FakeRegistries:
    """In-memory GHCR and Docker Hub: token service, manifests, blobs, and the monolithic upload protocol."""

    def __init__(self) -> None:
        self.manifests: dict[tuple[str, str, str], tuple[bytes, str]] = {}
        self.blobs: dict[tuple[str, str, str], bytes] = {}
        self.uploads: list[tuple[str, str]] = []
        self.grant: list[str] | None = None  # None grants everything the scope asks for
        self.issued: set[str] = set()  # registry tokens the token service has handed out
        self.token_status = 200
        self.blob_stored_digest_check = True

    def add_blob(self, host: str, path: str, data: bytes) -> str:
        digest = _digest(data)
        self.blobs[(host, path, digest)] = data
        return digest

    def __call__(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        if request.url.path == "/token":
            return self._token(request)
        path = request.url.path
        writing = request.method in {"POST", "PUT"}
        if writing and request.headers.get("Authorization") not in {f"Bearer {token}" for token in self.issued}:
            return httpx.Response(401)
        if (m := re.fullmatch(r"/v2/(.+)/blobs/uploads/", path)) and request.method == "POST":
            location = f"/v2/{m.group(1)}/blobs/uploads/upload-1"
            return httpx.Response(202, headers={"Location": location})
        if (m := re.fullmatch(r"/v2/(.+)/blobs/uploads/(upload-1)", path)) and request.method == "PUT":
            data = request.read()
            wanted = request.url.params.get("digest", "")
            if self.blob_stored_digest_check and _digest(data) != wanted:
                return httpx.Response(400)
            self.blobs[(host, m.group(1), wanted)] = data
            self.uploads.append((m.group(1), wanted))
            return httpx.Response(201, headers={"Location": f"/v2/{m.group(1)}/blobs/{wanted}"})
        if (m := re.fullmatch(r"/v2/(.+)/manifests/(.+)", path)):
            name, ref = m.group(1), m.group(2)
            if request.method == "PUT":
                body = request.read()
                media = request.headers.get("Content-Type", "")
                self.manifests[(host, name, ref)] = (body, media)
                self.manifests[(host, name, _digest(body))] = (body, media)
                return httpx.Response(201)
            found = self.manifests.get((host, name, ref))
            if found is None:
                return httpx.Response(404)
            body, media = found
            return httpx.Response(200, content=body, headers={"Docker-Content-Digest": _digest(body), "Content-Type": media})
        if (m := re.fullmatch(r"/v2/(.+)/blobs/(sha256:[0-9a-f]+)", path)):
            key = (host, m.group(1), m.group(2))
            if request.method == "HEAD":
                return httpx.Response(200 if key in self.blobs else 404)
            data = self.blobs.get(key)
            return httpx.Response(404) if data is None else httpx.Response(200, content=data)
        return httpx.Response(404)

    def _token(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "auth.docker.io":
            basic = base64.b64encode(b"example-user:hub-pat").decode()
            accepted = {f"Bearer {HUB_SESSION}", f"Basic {basic}"}
            if request.headers.get("Authorization") not in accepted:
                return httpx.Response(401)
        if self.token_status != 200:
            return httpx.Response(self.token_status)
        scope = request.url.params["scope"]
        _, name, actions = scope.split(":")
        granted = actions.split(",") if self.grant is None else self.grant
        claims = {"access": [{"type": "repository", "name": name, "actions": granted}]}
        token = _jwt(claims)
        self.issued.add(token)
        return httpx.Response(200, json={"token": token})


@pytest.fixture
def registries() -> FakeRegistries:
    return FakeRegistries()


@pytest.fixture
def client(registries: FakeRegistries) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(registries))


def _seed_source(registries: FakeRegistries, layers: list[bytes]) -> tuple[bytes, str]:
    for layer in layers:
        registries.add_blob("ghcr.io", REPO, layer)
    registries.add_blob("ghcr.io", REPO, b'{"architecture":"amd64"}')
    body, digest = _manifest(layers)
    registries.manifests[("ghcr.io", REPO, TAG)] = (body, "application/vnd.oci.image.manifest.v1+json")
    return body, digest


def _open(client: httpx.Client) -> tuple[_copy.Registry, _copy.Registry]:
    source = _copy.open_registry(_copy.GHCR, REPO, actions="pull", client=client)
    destination = _copy.open_registry(_copy.DOCKER_HUB, REPO, actions="pull,push", client=client, bearer=HUB_SESSION)
    return source, destination


def test_a_copy_moves_the_manifest_and_every_layer_with_the_same_digest(registries, client):
    _, digest = _seed_source(registries, [b"layer-one", b"layer-two"])
    source, destination = _open(client)
    messages: list[str] = []

    copied = _copy.copy_image(source, REPO, TAG, destination, REPO, TAG, progress=messages.append)

    assert copied == digest
    assert registries.manifests[("registry-1.docker.io", REPO, TAG)][0] == registries.manifests[("ghcr.io", REPO, TAG)][0]
    assert ("registry-1.docker.io", REPO, digest) in registries.manifests
    assert {digest_value for _, digest_value in registries.uploads} == {
        _digest(b"layer-one"), _digest(b"layer-two"), _digest(b'{"architecture":"amd64"}'),
    }
    assert messages == ["Copied 3 layers; 0 were already on Docker Hub."]


def test_a_layer_already_on_docker_hub_is_not_uploaded_again(registries, client):
    _seed_source(registries, [b"layer-one", b"layer-two"])
    registries.add_blob("registry-1.docker.io", REPO, b"layer-one")
    source, destination = _open(client)

    _copy.copy_image(source, REPO, TAG, destination, REPO, TAG)

    uploaded = {digest for _, digest in registries.uploads}
    assert _digest(b"layer-one") not in uploaded
    assert _digest(b"layer-two") in uploaded


def test_an_index_copies_each_child_manifest_before_the_index(registries, client):
    child_body, child_digest = _manifest([b"only-layer"])
    registries.add_blob("ghcr.io", REPO, b"only-layer")
    registries.add_blob("ghcr.io", REPO, b'{"architecture":"amd64"}')
    registries.manifests[("ghcr.io", REPO, child_digest)] = (child_body, "application/vnd.oci.image.manifest.v1+json")
    index = {
        "schemaVersion": 2,
        "mediaType": "application/vnd.oci.image.index.v1+json",
        "manifests": [{"mediaType": "application/vnd.oci.image.manifest.v1+json", "digest": child_digest, "size": len(child_body)}],
    }
    index_body = json.dumps(index).encode()
    registries.manifests[("ghcr.io", REPO, TAG)] = (index_body, "application/vnd.oci.image.index.v1+json")
    source, destination = _open(client)

    copied = _copy.copy_image(source, REPO, TAG, destination, REPO, TAG)

    assert copied == _digest(index_body)
    assert registries.manifests[("registry-1.docker.io", REPO, child_digest)][0] == child_body
    assert registries.manifests[("registry-1.docker.io", REPO, TAG)][0] == index_body


def test_a_manifest_that_does_not_match_its_digest_is_refused(registries):
    registries.manifests[("ghcr.io", REPO, TAG)] = (b'{"layers": []}', "application/vnd.oci.image.manifest.v1+json")

    def lying_digest(request: httpx.Request) -> httpx.Response:
        response = registries(request)
        if request.method == "GET" and request.url.path.endswith(f"/manifests/{TAG}"):
            return httpx.Response(200, content=response.content, headers={"Docker-Content-Digest": _digest(b"other")})
        return response

    source = _copy.open_registry(
        _copy.GHCR, REPO, actions="pull", client=httpx.Client(transport=httpx.MockTransport(lying_digest))
    )

    with pytest.raises(CopyError, match="does not match"):
        source.manifest(REPO, TAG)


def test_a_registry_token_can_be_requested_with_a_pat_basic_auth(registries, client):
    destination = _copy.open_registry(
        _copy.DOCKER_HUB, REPO, actions="pull,push", client=client, basic_auth=("example-user", "hub-pat")
    )

    assert destination.granted(REPO) == frozenset({"pull", "push"})


def test_a_token_that_grants_only_pull_reports_no_push(registries, client):
    registries.grant = ["pull"]

    destination = _copy.open_registry(_copy.DOCKER_HUB, REPO, actions="pull,push", client=client, bearer=HUB_SESSION)

    assert destination.granted(REPO) == frozenset({"pull"})


def test_a_token_the_registry_refuses_names_the_refusal_without_a_token(registries, client):
    with pytest.raises(CopyError, match="did not grant pull,push access") as caught:
        _copy.open_registry(_copy.DOCKER_HUB, REPO, actions="pull,push", client=client, bearer="wrong-session")

    assert "wrong-session" not in str(caught.value)


def test_a_layer_served_through_a_redirect_is_copied_only_by_a_client_that_follows_it(registries):
    _seed_source(registries, [b"layer-one"])
    layer_digest = _digest(b"layer-one")
    layer = registries.blobs.pop(("ghcr.io", REPO, layer_digest))

    def behind_cdn(request: httpx.Request) -> httpx.Response:
        if request.url.host == "ghcr.io" and request.url.path.endswith(f"/blobs/{layer_digest}"):
            return httpx.Response(307, headers={"Location": "https://cdn.example/blob"})
        if request.url.host == "cdn.example":
            return httpx.Response(200, content=layer)
        return registries(request)

    without_redirects = httpx.Client(transport=httpx.MockTransport(behind_cdn))
    source, destination = _open(without_redirects)
    with pytest.raises(CopyError, match="did not return a layer"):
        _copy.copy_image(source, REPO, TAG, destination, REPO, TAG)

    following = httpx.Client(transport=httpx.MockTransport(behind_cdn), follow_redirects=True)
    source, destination = _open(following)
    _copy.copy_image(source, REPO, TAG, destination, REPO, TAG)

    assert ("registry-1.docker.io", REPO, layer_digest) in registries.blobs


def test_a_token_without_an_access_claim_states_no_grant():
    assert _copy.granted_actions("not-a-jwt", REPO) is None
    assert _copy.granted_actions(_jwt({"sub": "someone"}), REPO) is None
    assert _copy.granted_actions(_jwt({"access": []}), REPO) == frozenset()
