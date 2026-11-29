"""Real serialized Claude login state transitions with an in-memory Modal volume boundary."""

from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from sandbox import claude_profiles
from sandbox.apps._state_rpc import FactoryStateClient, dispatch_state_operation
from sandbox.apps._store import FactoryStateStore
from sandbox.claude_login import _authority


class Volume:
    def __init__(self, key):
        self.object_id, self.files = str(key), {}
        self.upload_error = False

    def hydrate(self):
        pass

    def listdir(self, path):
        if path not in self.files:
            raise FileNotFoundError(path)
        return [SimpleNamespace(path=path)]

    def read_file(self, path):
        if path not in self.files:
            raise FileNotFoundError(path)
        return [self.files[path]]

    def remove_file(self, path, recursive=False):
        if path not in self.files:
            raise FileNotFoundError(path)
        del self.files[path]

    @contextmanager
    def batch_upload(self, **kwargs):
        volume = self
        class Upload:
            def put_file(self, stream, path, mode):
                assert mode == 0o600
                if volume.upload_error:
                    raise OSError("private failure detail")
                volume.files[path] = stream.read()
        yield Upload()


@pytest.fixture
def pool(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROFILE_VOLUME_PREFIX", "claude-profiles")
    monkeypatch.setattr(_authority, "load_profiles_config", lambda: {
        "one": {"environment": "dev"}, "two": {"environment": "prod"}})
    monkeypatch.setattr(_authority, "get_active_profile_name", lambda: "one")
    monkeypatch.setattr(_authority, "get_client_for_profile", lambda name: name)
    volumes = {}
    def lookup(name, *, client=None, environment_name=None, **kwargs):
        key = (client, environment_name, name)
        return volumes.setdefault(key, Volume(key))
    monkeypatch.setattr(claude_profiles.modal.Volume, "from_name", lookup)
    monkeypatch.setattr(claude_profiles, "_owner_state", lambda volume, client, **kwargs:
        ("in use", "existing-sandbox") if "/owner.json" in volume.files else ("available", None))
    authority = FactoryStateStore(tmp_path)
    client = FactoryStateClient(lambda op, args, kw: dispatch_state_operation(authority, op, args, kw))
    def op(action, label="A", scope=None, **kwargs):
        return client.claude_profile_operation(action, scope or {}, label=label, **kwargs)
    def volume(label="A", profile="one", testing=False):
        op("status", scope={"profile": profile, "testing": testing})
        env = "dev" if profile == "one" else "prod"
        return volumes[(profile, env, ("test-" if testing else "") + "claude-profiles-" + label.lower())]
    return SimpleNamespace(op=op, client=client, store=authority, volume=volume, volumes=volumes)
