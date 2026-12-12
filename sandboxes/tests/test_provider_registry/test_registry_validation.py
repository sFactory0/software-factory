"""A registry with a bad row fails when it loads, before it ships (ADR 0148 decision 3)."""

import pytest

from sandbox import codex_profiles
from sandbox.providers._registry import Automation, Provider, validate


def test_a_pool_prefix_without_one_host_configuration_key_is_refused():
    from dataclasses import replace

    from sandbox.providers._registry import _pool_setting_key

    unseeded = Provider(id="codex", title="Codex", pool=replace(codex_profiles.ADAPTER, prefix_env="NOT_A_KEY"))
    with pytest.raises(ValueError, match="exactly one volume-prefix Host Configuration key"):
        _pool_setting_key(unseeded)


@pytest.mark.parametrize("rows, message", [
    ((Provider(id="codex", title="Codex"), Provider(id="codex", title="Other")), "more than once"),
    ((Provider(id="", title="Blank"),), "non-empty text"),
    ((Provider(id="opencode", title="OpenCode", quota="weekly"),), "unknown quota kind"),
    ((Provider(id="codex", title="Codex", quota="pool"),), "draws its quota from a pool"),
    ((Provider(id="claude", title="Claude", pool=codex_profiles.ADAPTER),), "another Provider"),
    ((Provider(id="codex", title="Codex", automation=Automation(driver="", binary="codex")),), "driver and binary"),
    ((Provider(id="codex", title="Codex", host_signin_files=()),), "lists no host sign-in files"),
])
def test_bad_rows_are_refused(rows, message):
    with pytest.raises(ValueError, match=message):
        validate(rows)
