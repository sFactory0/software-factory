"""Parallel App-scoped Sandbox listing and single tag fetch reuse for inspection."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor as RealThreadPoolExecutor
import threading
from unittest.mock import MagicMock, patch

from sandbox._profile_listing import _inspect_sandbox, _query_profile_sandboxes
from sandbox._sandbox_listing import list_raw_sandboxes
from sandbox._sandbox_metadata import resolve_app_name, resolve_instance_name
import pytest

pytestmark = pytest.mark.slow_sandbox


class FakeEnvironment:
    def __init__(self, app_ids):
        self.apps = MagicMock()
        self.apps.list = MagicMock(return_value=[MagicMock(app_id=app_id) for app_id in app_ids])


def test_parallel_listing_uses_bounded_six_workers_and_preserves_app_and_in_app_order():
    apps = [f"ap-{index}" for index in range(8)]
    environment = FakeEnvironment(apps)
    active = 0
    max_active = 0
    lock = threading.Lock()
    six_running = threading.Event()
    release = threading.Event()

    def sandbox_list(*, app_id, client):
        nonlocal active, max_active
        assert app_id is not None
        with lock:
            active += 1
            max_active = max(max_active, active)
            if active >= 6:
                six_running.set()
        release.wait(5)
        with lock:
            active -= 1
        return [f"{app_id}-first", f"{app_id}-second"]

    executor_calls = []

    def executor_spy(*args, **kwargs):
        executor_calls.append(kwargs)
        return RealThreadPoolExecutor(*args, **kwargs)

    with patch("modal.Environment.from_context", return_value=environment), \
            patch("sandbox._sandbox_listing.ThreadPoolExecutor", side_effect=executor_spy), \
            patch("modal.Sandbox.list", side_effect=sandbox_list):
        box: dict[str, object] = {}

        def run():
            box["rows"] = list_raw_sandboxes(object(), None)

        worker = threading.Thread(target=run)
        worker.start()
        try:
            assert six_running.wait(3), "expected one worker per App up to six"
            assert max_active == 6
        finally:
            release.set()
            worker.join(5)

    assert executor_calls == [{"max_workers": 6}]
    assert box["rows"] == [f"{app_id}-{part}" for app_id in apps for part in ("first", "second")]


def test_single_app_and_no_app_listing_are_direct_without_an_executor():
    single = FakeEnvironment(["ap-1"])
    with patch("modal.Environment.from_context", return_value=single), \
            patch("sandbox._sandbox_listing.ThreadPoolExecutor", side_effect=AssertionError("single App is direct")), \
            patch("modal.Sandbox.list", return_value=["sb-1"]) as sandbox_list:
        assert list_raw_sandboxes(object(), None) == ["sb-1"]
    sandbox_list.assert_called_once()
    assert sandbox_list.call_args.kwargs["app_id"] == "ap-1"

    empty = FakeEnvironment([])
    with patch("modal.Environment.from_context", return_value=empty), \
            patch("modal.Sandbox.list", side_effect=AssertionError("no App means no Sandbox.list")):
        assert list_raw_sandboxes(object(), None) == []


def test_explicit_app_id_path_is_direct_and_never_resolves_environment():
    client = object()
    with patch("modal.Environment.from_context", side_effect=AssertionError("direct App path needs no Environment")), \
            patch("modal.Sandbox.list", return_value=["sb"]) as sandbox_list:
        assert list_raw_sandboxes(client, "ap-direct") == ["sb"]
    sandbox_list.assert_called_once_with(app_id="ap-direct", client=client)


def test_environment_is_resolved_once_apps_listed_once_and_no_environment_wide_sandbox_list():
    environment = FakeEnvironment(["ap-1", "ap-2", "ap-3"])
    client = object()
    calls = []

    def sandbox_list(*, app_id=None, client=None):
        calls.append(app_id)
        assert app_id is not None, "environment-wide Sandbox.list is deprecated and forbidden"
        return []

    with patch("modal.Environment.from_name", return_value=environment) as from_name, \
            patch("modal.Sandbox.list", side_effect=sandbox_list):
        assert list_raw_sandboxes(client, None, "dev") == []

    from_name.assert_called_once_with("dev", client=client)
    environment.apps.list.assert_called_once_with()
    assert calls == ["ap-1", "ap-2", "ap-3"]


def test_one_failing_app_fails_the_whole_profile_with_sandbox_listing_failure_and_no_rows():
    environment = FakeEnvironment(["ap-1", "ap-2", "ap-3"])

    def sandbox_list(*, app_id, client):
        if app_id == "ap-2":
            raise RuntimeError("app listing failed")
        return [MagicMock()]

    failures = []
    with patch("modal.Environment.from_context", return_value=environment), \
            patch("modal.Sandbox.list", side_effect=sandbox_list):
        rows = _query_profile_sandboxes(object(), "alpha", "software-factory", True, failures)

    assert rows == []
    assert failures == [{"profile": "alpha", "step": "sandbox listing", "error": "app listing failed"}]


class FakeSandbox:
    def __init__(self, *, running: bool):
        self.object_id = "sb-1"
        self.poll_value = None if running else 0
        self._app_id = "ap-1"
        self.tags = {
            "instance_name": "software-factory-1",
            "app_name": "software-factory",
            "created_at": "2026-12-27T09:00:00+00:00",
        }
        self.get_tags_calls = 0
        self.exec_calls = []

    def poll(self):
        return self.poll_value

    def get_tags(self):
        self.get_tags_calls += 1
        return self.tags

    def tunnels(self, timeout=2):
        return {}

    def exec(self, *args, **kwargs):
        self.exec_calls.append(args)
        raise AssertionError("tagged sandboxes need no exec")


def test_running_inspection_fetches_tags_once_and_reuses_them_for_both_resolvers():
    sb = FakeSandbox(running=True)
    row = _inspect_sandbox(sb, "alpha", None, True)

    assert sb.get_tags_calls == 1
    assert sb.exec_calls == []
    assert row["name"] == "software-factory-1"
    assert row["app_name"] == "software-factory"
    assert row["software_factory_commit"] is None


def test_stopped_inspection_fetches_tags_once_and_reuses_them_for_both_resolvers():
    sb = FakeSandbox(running=False)
    row = _inspect_sandbox(sb, "alpha", None, True)

    assert sb.get_tags_calls == 1
    assert sb.exec_calls == []
    assert row["name"] == "software-factory-1"
    assert row["app_name"] == "software-factory"
    assert row["running"] is False


class NoTagsSandbox:
    def __init__(self):
        self.object_id = "sb-2"
        self.get_tags_calls = 0

    def get_tags(self):
        self.get_tags_calls += 1
        return {"instance_name": "from-rpc", "app_name": "from-rpc"}


def test_resolvers_default_to_get_tags_once_and_reuse_supplied_tags_without_reading_them_again():
    sb = NoTagsSandbox()
    assert resolve_instance_name(sb) == "from-rpc"
    assert resolve_app_name(sb) == "from-rpc"
    assert sb.get_tags_calls == 2

    class Trap(NoTagsSandbox):
        def get_tags(self):
            raise AssertionError("supplied tags must not be fetched again")

    trap = Trap()
    assert resolve_instance_name(trap, allow_exec=False, tags={"instance_name": "given"}) == "given"
    assert resolve_app_name(trap, allow_exec=False, tags={"app_name": "given-app"}) == "given-app"
    assert resolve_app_name(trap, fallback="ap-fallback", allow_exec=False, tags={"instance_name": "x"}) == "ap-fallback"


def test_resolvers_normalize_non_dict_tags_to_empty_mapping():
    class BadTags:
        object_id = "sb-3"

        def get_tags(self):
            return ["not", "a", "dict"]

    sb = BadTags()
    assert resolve_instance_name(sb, allow_exec=False) is None
    assert resolve_app_name(sb, fallback="ap-1", allow_exec=False) == "ap-1"
    assert resolve_instance_name(sb, allow_exec=False, tags=object()) is None
    assert resolve_app_name(sb, fallback="ap-2", allow_exec=False, tags="bad") == "ap-2"
