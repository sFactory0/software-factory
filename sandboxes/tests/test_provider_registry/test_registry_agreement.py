"""Agreement tests: explicit typed copies and the registry name the same Providers (ADR 0148 decisions 2, 3 and 5)."""

from typing import get_args

import pytest

from sandbox import claude_profiles, codex_profiles
from sandbox.automations._models import Provider as AutomationProvider
from sandbox.providers import ids, sharing_of, titles, with_automation, with_quota
from sandbox.quotas import _runner
from sandbox.quotas._models import ProfileResult
from sandbox.quotas._policy import PingSettings
from sandbox.sign_in_volumes import _layout
from sandbox.writing_model import _leases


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


@pytest.mark.parametrize("module", [codex_profiles, claude_profiles], ids=["codex", "claude"])
def test_profile_and_layout_titles_match_the_provider_registry(module):
    title = titles()[module.PROVIDER]
    assert module.TITLE == title
    assert _layout.layout_for(module.PROVIDER).title == title


def test_writing_model_titles_match_the_provider_registry():
    assert _leases.TITLES == titles()


def test_exclusive_and_shared_provider_sets_match_the_provider_registry():
    assert _layout.EXCLUSIVE == tuple(provider for provider in ids() if sharing_of(provider) == "exclusive")
    assert _layout.SHARED == tuple(provider for provider in ids() if sharing_of(provider) == "shared")
