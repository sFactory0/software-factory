"""Fakes for Modal Profile tests: nothing here reaches Modal, and every token below is a made-up value."""

import threading

from sandbox.apps import FactoryAppRecord
from sandbox.host_config import Rejected, Unavailable
from sandbox.host_config._modal_login import Token

ID = "ak-test-id-0000000000a1"
SECRET = "as-test-secret-0000000b2c3"
OTHER_ID = "ak-test-id-0000000000z9"
OTHER_SECRET = "as-test-secret-0000000y8x7"
THIRD_ID, THIRD_SECRET = "ak-test-id-0000000000q5", "as-test-secret-0000000p4o3"
EVERY_SECRET = (ID, SECRET, OTHER_ID, OTHER_SECRET, THIRD_ID, THIRD_SECRET)


class FakeVerifier:
    """Records each (token_id, token_secret) it was asked about and replays the scripted outcome."""

    def __init__(self):
        self.outcome = None
        self.calls = []

    def __call__(self, token_id, token_secret):
        self.calls.append((token_id, token_secret))
        if self.outcome is not None:
            raise self.outcome


class FakeProbe:
    """Stands in for what Modal reports about a profile: running sandboxes and held Sandbox Claims."""

    def __init__(self):
        self.running = 0
        self.claims = []
        self.error = None
        self.asked = []

    def running_sandboxes(self, name):
        self.asked.append(name)
        if self.error:
            raise self.error
        return self.running

    def held_claims(self, store, name):
        if self.error:
            raise self.error
        return list(self.claims)


class FakeLoginFlow:
    """Publishes a URL, then waits for the test to release it; optionally ignores cancellation to prove fencing."""

    URL = "https://modal.com/token-flow/tf-test"

    def __init__(self, token=None, error=None, ignore_stop=False, code=None):
        self.token = token
        self.error = error
        self.ignore_stop = ignore_stop
        self.code = code
        self.published = threading.Event()
        self.release = threading.Event()
        self.finished = threading.Event()
        self.calls = []

    def run(self, publish_url, stop, timeout, publish_code=None):
        self.calls.append(timeout)
        try:
            if self.error is not None:
                raise self.error
            if self.code is not None and publish_code is not None:
                publish_code(self.code)
            publish_url(self.URL)
            self.published.set()
            while not self.release.wait(0.01):
                if not self.ignore_stop and stop():
                    return None
            return self.token
        finally:
            self.finished.set()


class FakeClock:
    def __init__(self, value):
        self.value = value

    def __call__(self):
        return self.value


def workspace(app_id="app_1", profile="work", status="ready", title="Checkout"):
    return FactoryAppRecord(app_id=app_id, slug=app_id, title=title, prompt="p", profile=profile, status=status)


__all__ = [
    "EVERY_SECRET", "FakeClock", "FakeLoginFlow", "FakeProbe", "FakeVerifier", "ID", "OTHER_ID", "OTHER_SECRET",
    "Rejected", "SECRET", "THIRD_ID", "THIRD_SECRET", "Unavailable", "workspace",
]
