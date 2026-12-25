"""The Modal Token Flow adapter: publish the web URL, poll in slices, and stop without leaking a token."""

from types import SimpleNamespace

import pytest

from sandbox.host_config._modal_login import ModalTokenFlow


class FakeClient:
    def __init__(self, stub):
        self.stub = stub

    async def __aenter__(self):
        return SimpleNamespace(_stub=self.stub)

    async def __aexit__(self, *exc):
        return False


class Stub:
    def __init__(self, waits, code="ABCD-1234"):
        self.waits = list(waits)
        self.code = code
        self.create_calls = []
        self.wait_calls = []

    async def TokenFlowCreate(self, request):
        self.create_calls.append(request)
        return SimpleNamespace(
            web_url="https://modal.com/token-flow/tf-test",
            token_flow_id="tf-test",
            wait_secret="wait-secret",
            code=self.code,
        )

    async def TokenFlowWait(self, request, **kwargs):
        self.wait_calls.append((request, kwargs))
        return self.waits.pop(0)


class StubWithoutCodeField(Stub):
    """An SDK whose TokenFlowCreate response has no ``code`` attribute at all."""

    async def TokenFlowCreate(self, request):
        self.create_calls.append(request)
        return SimpleNamespace(
            web_url="https://modal.com/token-flow/tf-test",
            token_flow_id="tf-test",
            wait_secret="wait-secret",
        )


def install(monkeypatch, stub):
    seen_servers = []

    def anonymous(server_url):
        seen_servers.append(server_url)
        return FakeClient(stub)

    monkeypatch.setattr("modal.client._Client.anonymous", anonymous)
    return seen_servers


def test_the_adapter_publishes_the_url_and_returns_the_waited_token(monkeypatch):
    stub = Stub(
        [
            SimpleNamespace(timeout=True),
            SimpleNamespace(
                timeout=False,
                token_id="ak-test",
                token_secret="as-test",
                workspace_username="acme",
            ),
        ]
    )
    servers = install(monkeypatch, stub)
    urls, codes = [], []

    token = ModalTokenFlow().run(
        urls.append, lambda: False, 60, publish_code=codes.append
    )

    assert urls == ["https://modal.com/token-flow/tf-test"]
    assert codes == ["ABCD-1234"]
    published = repr(urls) + repr(codes)
    assert not any(value in published for value in ("wait-secret", "as-test", "ak-test"))
    assert (token.token_id, token.token_secret, token.workspace) == (
        "ak-test",
        "as-test",
        "acme",
    )
    assert "https://api.modal.com" in servers[0]
    assert len(stub.wait_calls) == 2
    first_request, first_kwargs = stub.wait_calls[0]
    assert (first_request.token_flow_id, first_request.wait_secret) == (
        "tf-test",
        "wait-secret",
    )
    assert first_request.timeout > 0 and first_kwargs["retry"] is None


def test_an_absent_code_is_not_published(monkeypatch):
    stub = Stub(
        [
            SimpleNamespace(
                timeout=False,
                token_id="ak-test",
                token_secret="as-test",
                workspace_username="acme",
            )
        ],
        code="",
    )
    install(monkeypatch, stub)
    urls, codes = [], []

    ModalTokenFlow().run(urls.append, lambda: False, 60, publish_code=codes.append)

    assert urls == ["https://modal.com/token-flow/tf-test"]
    assert codes == []


def test_an_sdk_without_the_code_field_still_publishes_the_url(monkeypatch):
    stub = StubWithoutCodeField(
        [
            SimpleNamespace(
                timeout=False,
                token_id="ak-test",
                token_secret="as-test",
                workspace_username="acme",
            )
        ]
    )
    install(monkeypatch, stub)
    urls, codes = [], []

    token = ModalTokenFlow().run(
        urls.append, lambda: False, 60, publish_code=codes.append
    )

    assert urls == ["https://modal.com/token-flow/tf-test"]
    assert codes == []
    assert (token.token_id, token.token_secret) == ("ak-test", "as-test")


def test_an_empty_completion_is_an_error_not_an_empty_token(monkeypatch):
    stub = Stub(
        [
            SimpleNamespace(
                timeout=False, token_id="", token_secret="", workspace_username=""
            )
        ]
    )
    install(monkeypatch, stub)

    with pytest.raises(RuntimeError, match="without credentials"):
        ModalTokenFlow().run(lambda _url: None, lambda: False, 60)


def test_the_adapter_returns_no_token_after_a_stop_and_sends_no_wait(monkeypatch):
    stub = Stub(
        [
            SimpleNamespace(
                timeout=False,
                token_id="ak-test",
                token_secret="as-test",
                workspace_username="acme",
            )
        ]
    )
    install(monkeypatch, stub)
    stopped = {"value": False}

    def publish(_url):
        stopped["value"] = True

    token = ModalTokenFlow().run(publish, lambda: stopped["value"], 60)

    assert token is None
    assert stub.wait_calls == []
