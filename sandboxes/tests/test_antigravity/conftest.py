"""Isolated Sign-in store, a scripted Google seam, and a synthetic native CLI. No network and no real Google account."""

import threading
from pathlib import Path

import httpx
import pytest

from antigravity_support import Clock, FakeGoogle, credentials_file, write_cli
from sandbox.antigravity import AntigravityFlow, _native
from sandbox.sign_ins import SignIns


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def signs(tmp_path, clock) -> SignIns:
    return SignIns(str(tmp_path / "factory.db"), clock=clock)


@pytest.fixture
def google(monkeypatch) -> FakeGoogle:
    """Every Google request the code makes goes to one scripted fake, through an httpx transport."""
    fake = FakeGoogle()
    real_client = httpx.Client

    def scripted_client(*args, **kwargs):
        kwargs.setdefault("transport", httpx.MockTransport(fake))
        return real_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", scripted_client)
    return fake


@pytest.fixture
def ready_card(signs):
    """Create a card with a ready Shared Sign-in holding the synthetic credentials. Returns (card id, sign-in id)."""
    def make(name: str = "Personal", *, identity: str | None = "google-sub-0001", refresh: str = "synthetic-refresh-0001",
             expires_at: float | None = None):
        card = signs.create_account("antigravity", name)
        sign_in_id = card["sign_ins"][0]["id"]
        signs.set_credentials(sign_in_id, credentials_file(refresh=refresh, expires_at=expires_at), identity=identity)
        return card["id"], sign_in_id
    return make


@pytest.fixture(autouse=True)
def cli(tmp_path, monkeypatch):
    """The synthetic CLI in place of the installed one, and a record of every native process: its directory and HOME."""
    binary = write_cli(tmp_path)
    monkeypatch.setattr(_native, "cli_path", lambda: binary)
    tracked: list[tuple] = []
    real_popen = _native.subprocess.Popen

    def popen(*args, **kwargs):
        process = real_popen(*args, **kwargs)
        command = args[0] if args else kwargs.get("args")
        if command and command[0] == binary:  # every other process in the session passes through untouched
            tracked.append((process, Path(kwargs["cwd"]), kwargs["env"]["HOME"]))
        return process

    monkeypatch.setattr(_native.subprocess, "Popen", popen)
    yield tracked
    for process, directory, home in tracked:
        assert process.poll() is not None, "a native login process outlived its attempt"
        assert not directory.exists(), "the native login left its temporary directory behind"
        assert home == str(directory)


@pytest.fixture
def workers():
    return []


@pytest.fixture
def flow(signs, cli, workers):
    """The login flow with real background workers. Teardown cancels whatever is still in flight and joins them."""
    def dispatch(*args):
        thread = threading.Thread(target=_native.run_login, args=args, daemon=True)
        workers.append(thread)
        thread.start()

    login = AntigravityFlow(dispatch=dispatch)
    yield login
    for card in signs.accounts("antigravity"):
        for sign_in in card["sign_ins"]:
            signs.cancel_login(sign_in["id"])
    for thread in workers:
        thread.join(timeout=10)
        assert not thread.is_alive(), "a login worker did not finish"


class NoWorker:
    """A dispatch that records each worker it is asked to start, and starts none: the attempt stays as the store left it."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def __call__(self, *args) -> None:
        self.calls.append(args)


@pytest.fixture
def no_worker(signs):
    recorder = NoWorker()
    yield recorder
    for card in signs.accounts("antigravity"):
        for sign_in in card["sign_ins"]:
            signs.cancel_login(sign_in["id"])


@pytest.fixture
def idle_flow(no_worker):
    return AntigravityFlow(dispatch=no_worker)
