"""Fakes for Credentials Transfer tests: two isolated hosts and scripted verification. Every credential is made up."""

import dataclasses
import secrets
import pty
import os
import select
import shutil
import time
from sandbox import age_passphrase as age
from sandbox.antigravity._models import Credentials, blob_of
from sandbox.apps._store import FactoryStateStore
from sandbox.credentials_transfer import CredentialsTransfer
from sandbox.host_config import HostConfig, Key, REGISTRY, Registry, Rejected, Unavailable, _validators as validators
from sandbox.host_config import ModalProfiles
from sandbox.opencode import KeyRejected, save_key
from sandbox.sign_ins import SignIns

PASSPHRASE = "correct horse battery staple"
LOGIN = "private-dashboard-password"
MODAL_ID, MODAL_SECRET = "ak-test-id-0000000000a1", "as-test-secret-0000000b2c3"
OTHER_MODAL_ID, OTHER_MODAL_SECRET = "ak-test-id-0000000000z9", "as-test-secret-0000000y8x7"
GITHUB = "ghp_test0123456789abcdefghijklmnopqrstuv"
TEST_TOKEN = "tok-live-0123456789abcd"
OPENCODE = "oc-test-key-0123456789abcdef"
REFRESH = "agy-refresh-0123456789abcdef"
AGY_CLIENT_SECRET = "agy-client-secret-0123456789"
EVERY_SECRET = (MODAL_ID, MODAL_SECRET, OTHER_MODAL_ID, OTHER_MODAL_SECRET, GITHUB, TEST_TOKEN, OPENCODE, REFRESH, AGY_CLIENT_SECRET)


class FastCrypto:
    """Opaque in-memory file handles for transfer orchestration tests; this is not encryption."""

    def __init__(self):
        self._files = {}

    def encrypt(self, plain, passphrase, armored=True):
        age.check_passphrase(passphrase)
        token = b"CT-TEST-OPAQUE-" + secrets.token_hex(32).encode("ascii")
        self._files[token] = (passphrase, plain)
        return token

    def decrypt(self, data, passphrase):
        entry = self._files.get(data)
        if entry is None:
            raise age.NotAnAgeFile("not an age file")
        if entry[0] != passphrase:
            raise age.NotDecryptable("could not decrypt")
        return entry[1]


FAST_CRYPTO = FastCrypto()
REAL_CRYPTO = age


class Script:
    """Records what each service was asked to verify and replays a scripted outcome per value (default: accept)."""

    def __init__(self):
        self.outcomes: dict = {}
        self.calls: list = []

    def check(self, *args):
        self.calls.append(args)
        outcome = self.outcomes.get(args[0])
        if outcome is not None:
            raise outcome


def registry(*extra: Key) -> Registry:
    """The real registry plus a verified GitHub-token Connection used by transfer tests."""
    github_test = Key(
        "github_token_test", "GitHub token", type="github-token", secret=True,
        validate=validators.github_token, verify=lambda value: None,
    )
    return Registry(REGISTRY.keys + (Key("test_token", "Test token", secret=True), github_test) + extra)


class Host:
    """One isolated Factory: its store, its Host Configuration, and fakes for every service a transfer verifies against."""

    def __init__(self, path, keys: Registry):
        self.script = Script()
        keys = Registry(tuple(dataclasses.replace(k, verify=self.script.check) if k.secret and k.verify else k for k in keys.keys))
        self.store = FactoryStateStore(path)
        self.config = HostConfig(self.store, keys, {})
        self.modal_script = Script()
        self.modal = ModalProfiles(self.store, verifier=lambda i, s: self.modal_script.check(i, s), probe=_NoProbe(), environ={})
        self.opencode_script = Script()
        self.usage = lambda key: self.opencode_script.check(key)
        self.signs = SignIns(self.store.database)

    def transfer(self, crypto=FAST_CRYPTO) -> CredentialsTransfer:
        # Real-crypto cases exercise the production default, including its wiring.
        options = {} if crypto is REAL_CRYPTO else {"_crypto": crypto}
        return CredentialsTransfer(self.store, self.config, self.modal, self.signs, _fetch=self.usage, **options)

    def add_antigravity(self, name="Personal", subject="google-sub", refresh=REFRESH):
        """A ready Antigravity Sign-in on a new card, written the way a verified login writes it."""
        card = self.signs.create_account("antigravity", name)
        blob = Credentials(access_token="short-lived", refresh_token=refresh, client_id="client", client_secret=AGY_CLIENT_SECRET)
        self.signs.set_credentials(card["sign_ins"][0]["id"], blob_of(blob), identity=subject)

    def fill(self):
        """A source host holding one of everything this slice carries."""
        self.modal.add("work", MODAL_ID, MODAL_SECRET, "main")
        self.modal.add("side", OTHER_MODAL_ID, OTHER_MODAL_SECRET)
        self.modal.set_default("side")
        self.config.save("github_token_test", GITHUB)
        self.config.save("test_token", TEST_TOKEN)
        save_key(self.signs, OPENCODE, fetch=self.usage)
        self.add_antigravity()
        return self


class _NoProbe:
    def running_sandboxes(self, name):
        return 0

    def held_claims(self, store, name):
        return []


def age_decrypt(path, passphrase, out):
    """Decrypt with the standard ``age`` command, which only reads its passphrase from a terminal, through a pty."""
    pid, fd = pty.fork()
    if pid == 0:
        os.execvp("age", ["age", "-d", "-o", str(out), str(path)])
    sent, deadline, seen = False, time.time() + 60, b""
    while time.time() < deadline:
        ready, _, _ = select.select([fd], [], [], 0.5)
        if ready:
            try:
                chunk = os.read(fd, 1024)
            except OSError:
                break
            if not chunk:
                break
            seen += chunk
            if b"passphrase" in seen.lower() and not sent:
                os.write(fd, passphrase.encode() + b"\n")
                sent = True
    _, status = os.waitpid(pid, 0)
    return os.waitstatus_to_exitcode(status)


AGE_AVAILABLE = shutil.which("age") is not None

__all__ = ["AGE_AVAILABLE", "EVERY_SECRET", "GITHUB", "Host", "KeyRejected", "LOGIN", "MODAL_ID", "MODAL_SECRET", "OPENCODE", "PASSPHRASE",
           "REFRESH", "Rejected", "TEST_TOKEN", "Unavailable", "age_decrypt", "registry"]
