"""Agreement tests: explicit typed copies and the registry name the same Providers (ADR 0148 decisions 2, 3 and 5)."""

from typing import get_args

from sandbox.automations._models import Provider as AutomationProvider
from sandbox.providers import ids, titles, with_automation, with_quota
from sandbox.quotas import _runner
from sandbox.quotas._models import ProfileResult
from sandbox.quotas._policy import PingSettings


def test_ping_settings_fields_are_exactly_the_providers_with_a_quota():
    assert set(PingSettings.model_fields) == {row.id for row in with_quota()}


def test_quota_provider_literal_equals_the_registry_ids():
    literal = get_args(ProfileResult.model_fields["provider"].annotation)
    assert set(literal) == set(ids())


def test_automation_provider_literal_equals_the_providers_with_an_automation_entry():
    assert set(get_args(AutomationProvider)) == {row.id for row in with_automation()}


def test_every_quota_provider_has_an_opener_and_no_other_does():
    assert set(_runner._OPENERS) == {row.id for row in with_quota()}


def test_title_maps_are_derived_from_the_registry():
    assert titles() == {"codex": "Codex", "claude": "Claude", "antigravity": "Antigravity", "opencode": "OpenCode"}
