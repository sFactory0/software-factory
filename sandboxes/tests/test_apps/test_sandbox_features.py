"""Sandbox Features records and the Builder matching rule (ADR 0121)."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from sandbox.apps import CreateAppPayload, FactoryAppRecord, FactoryStateStore, LaunchCoordinator
from sandbox.apps._features import FeatureRequirements, SandboxFeatures, unmet
import pytest

pytestmark = pytest.mark.slow_sandbox


def _features(sandbox_id: str = "sb-1", **overrides) -> SandboxFeatures:
    base = dict(sandbox_id=sandbox_id, profile="alpha", t3=True, t3_url="https://t3.example/sb-1", origin="sandboxes")
    base.update(overrides)
    return SandboxFeatures(**base)


def _app(app_id: str, sandbox_id: str | None, **overrides) -> FactoryAppRecord:
    return FactoryAppRecord(app_id=app_id, slug=app_id, title=app_id, prompt="p", sandbox_id=sandbox_id, **overrides)


class TestSandboxFeatureRecords(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = FactoryStateStore(root_dir=Path(self._tmp.name))

    def test_record_roundtrips_and_a_second_record_for_the_same_sandbox_replaces_it(self):
        self.store.record_sandbox_features(_features(vm=True, memory=1))
        self.store.record_sandbox_features(_features(vm=True, memory=4, browser=True))

        stored = self.store.get_sandbox_features("sb-1")
        self.assertEqual((stored.profile, stored.vm, stored.memory, stored.browser), ("alpha", True, 4, True))
        self.assertEqual([item.sandbox_id for item in self.store.list_sandbox_features()], ["sb-1"])
        self.assertIsNone(self.store.get_sandbox_features("sb-unknown"))

    def test_booting_sandbox_is_listed_at_once_then_promoted_and_waiters_follow_it(self):
        booting = self.store.begin_booting_sandbox("req_owner", _features("ignored", origin="builder"))
        self.assertEqual((booting.sandbox_id, booting.status), ("booting-req_owner", "booting"))
        self.assertEqual([item.status for item in self.store.list_sandbox_features()], ["booting"])
        self.store.save_app(_app("app_waiter", booking_id := booting.sandbox_id))

        ready = self.store.promote_booting_sandbox("req_owner", _features("sb-real", origin="builder"))

        self.assertEqual((ready.sandbox_id, ready.status), ("sb-real", "ready"))
        self.assertEqual([item.sandbox_id for item in self.store.list_sandbox_features()], ["sb-real"])
        self.assertIsNone(self.store.get_sandbox_features(booking_id))
        self.assertEqual(self.store.get_app("app_waiter").sandbox_id, "sb-real")

    def test_the_booting_workspace_points_at_its_sandbox_until_promoted_and_forgets_it_on_failure(self):
        coord = LaunchCoordinator(store=self.store, env={})
        owner, launch = coord.create_and_dispatch(CreateAppPayload(prompt="Owner"))
        other, other_launch = coord.create_and_dispatch(CreateAppPayload(prompt="Other"))

        self.store.begin_booting_sandbox(launch.request_id, _features("ignored", origin="builder"))
        self.store.begin_booting_sandbox(other_launch.request_id, _features("ignored", origin="builder"))
        self.assertEqual(self.store.get_app(owner.app_id).requested_sandbox_id, f"booting-{launch.request_id}")

        self.store.promote_booting_sandbox(launch.request_id, _features("sb-real", origin="builder"))
        self.store.fail_booting_sandbox(other_launch.request_id)

        self.assertEqual(self.store.get_app(owner.app_id).requested_sandbox_id, "sb-real")
        self.assertIsNone(self.store.get_app(other.app_id).requested_sandbox_id)

    def test_a_failed_boot_disappears_from_the_list(self):
        self.store.begin_booting_sandbox("req_owner", _features("ignored", origin="builder"))

        self.store.fail_booting_sandbox("req_owner")

        self.assertEqual(self.store.list_sandbox_features(), [])

    def test_an_openshell_record_appears_as_a_running_sandbox_with_its_device(self):
        from sandbox.apps._sandbox_listing import enrich_sandbox_listing

        self.store.record_sandbox_features(_features(
            "openshell-device-1-box-1", backend="openshell", device_id="device-1", device_name="laptop",
            t3_url="https://sandbox.example", t3_pair_url="https://sandbox.example/pair#token=x",
        ))
        listed = enrich_sandbox_listing(self.store, [])
        self.assertEqual(len(listed), 1)
        row = listed[0]
        self.assertEqual((row["id"], row["backend"], row["device_name"], row["running"]),
                         ("openshell-device-1-box-1", "openshell", "laptop", True))
        self.assertEqual(row["t3_pair_url"], "https://sandbox.example/pair#token=x")

    def test_listing_exposes_the_factory_creation_commit_for_every_backend_and_modal_tags(self):
        from sandbox.apps._sandbox_listing import enrich_sandbox_listing

        self.store.record_sandbox_features(_features(
            "openshell-device-1-box-1", backend="openshell", device_id="device-1",
            software_factory_commit="A" * 40,
        ))
        self.store.record_sandbox_features(_features(
            "docker-box-1", backend="docker", software_factory_commit="B" * 40,
        ))
        self.store.record_sandbox_features(_features("sb-modal-features", software_factory_commit="C" * 40))
        modal_with_tag = {
            "id": "sb-modal-features", "name": "modal", "running": True, "app_name": "app", "profile": "alpha",
            "software_factory_commit": "D" * 40,
        }
        modal_legacy = {
            "id": "sb-modal-legacy", "name": "legacy", "running": True, "app_name": "app", "profile": "alpha",
            "software_factory_commit": "E" * 40,
        }
        rows = {row["id"]: row for row in enrich_sandbox_listing(self.store, [modal_with_tag, modal_legacy])}
        self.assertEqual(rows["openshell-device-1-box-1"]["software_factory_commit"], "a" * 40)
        self.assertEqual(rows["docker-box-1"]["software_factory_commit"], "b" * 40)
        self.assertEqual(rows["sb-modal-features"]["software_factory_commit"], "c" * 40)
        self.assertEqual(rows["sb-modal-legacy"]["software_factory_commit"], "e" * 40)

    def test_a_docker_record_appears_running_until_its_expiry(self):
        from datetime import UTC, datetime, timedelta

        from sandbox.apps._sandbox_listing import enrich_sandbox_listing

        def iso(delta):
            return (datetime.now(UTC) + delta).replace(microsecond=0).isoformat().replace("+00:00", "Z")

        future = iso(timedelta(hours=1))
        self.store.record_sandbox_features(_features(
            "docker-box-1", backend="docker", expires_at=future,
            t3_url="https://sandbox.example", t3_pair_url="https://sandbox.example/pair#token=x",
        ))
        self.store.record_sandbox_features(_features(
            "docker-expired", backend="docker", expires_at=iso(timedelta(hours=-1)),
        ))
        listed = enrich_sandbox_listing(self.store, [])
        self.assertEqual([row["id"] for row in listed], ["docker-box-1"])
        self.assertEqual((listed[0]["backend"], listed[0]["running"]), ("docker", True))
        self.assertEqual(listed[0]["expires_at"], future)

    def test_deleting_apps_for_a_terminated_sandbox_also_drops_its_record(self):
        self.store.record_sandbox_features(_features("sb-1"))
        self.store.record_sandbox_features(_features("sb-2"))
        self.store.save_app(_app("app_1", "sb-1"))

        self.store.delete_apps_for_sandbox("sb-1")

        self.assertEqual([item.sandbox_id for item in self.store.list_sandbox_features()], ["sb-2"])


class TestBuilderMatchingRule(unittest.TestCase):
    def test_a_sandbox_with_more_features_than_required_matches(self):
        required = FeatureRequirements(profile="alpha", browser=True)
        self.assertEqual(unmet(required, _features(browser=True, react_native=True, vm=True)), [])

    def test_a_missing_required_feature_does_not_match(self):
        for flag in ("vm", "react_native", "xfce", "modal", "sops"):
            with self.subTest(flag=flag):
                required = FeatureRequirements(profile="alpha", **{flag: True})
                self.assertIn(flag, unmet(required, _features()))

    def test_profile_and_testing_mode_must_match_exactly(self):
        self.assertIn("profile", unmet(FeatureRequirements(profile="beta"), _features()))
        self.assertIn("profile", unmet(FeatureRequirements(profile=None), _features()))
        self.assertIn("testing", unmet(FeatureRequirements(profile="alpha", testing=True), _features()))
        self.assertIn("testing", unmet(FeatureRequirements(profile="alpha"), _features(testing=True)))
        self.assertEqual(unmet(FeatureRequirements(profile=None), _features(profile=None)), [])

    def test_t3_is_always_required(self):
        self.assertIn("t3", unmet(FeatureRequirements(profile="alpha"), _features(t3=False)))

    def test_requirements_from_a_workspace_fold_xfce_into_vm_and_expo_into_react_native_and_ignore_settings(self):
        app = _app("app_1", None, profile="alpha", xfce=True, mobile_app=True, memory=8, t3_port=9999, full_clone=True,
                   modal=False, sops=False, no_t3_persist=True)

        required = FeatureRequirements.for_app(app)

        self.assertEqual((required.vm, required.xfce, required.react_native), (True, True, True))
        self.assertEqual(unmet(required, _features(vm=True, xfce=True, react_native=True, memory=1)), [])
        self.assertIn("react_native", unmet(required, _features(vm=True, xfce=True)))


if __name__ == "__main__":
    unittest.main()
