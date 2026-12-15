"""A registry with a bad row fails when it loads, before it ships (ADR 0148 decision 3)."""

import pytest

from sandbox.providers._registry import Automation, Provider, validate


@pytest.mark.parametrize("rows, message", [
    ((Provider(id="codex", title="Codex"), Provider(id="codex", title="Other")), "more than once"),
    ((Provider(id="", title="Blank"),), "non-empty text"),
    ((Provider(id="opencode", title="OpenCode", quota="weekly"),), "unknown quota kind"),
    ((Provider(id="codex", title="Codex", automation=Automation(driver="", binary="codex")),), "driver and binary"),
    ((Provider(id="codex", title="Codex", host_signin_files=()),), "lists no host sign-in files"),
    ((Provider(id="codex", title="Codex", sharing="several"),), "unknown sharing mode"),
    ((Provider(id="codex", title="Codex", sign_in_files=("auth.json", "auth.json")),), "repeated sign-in file"),
])
def test_bad_rows_are_refused(rows, message):
    with pytest.raises(ValueError, match=message):
        validate(rows)


def test_a_quota_draws_from_any_kind_without_a_pool_declaration():
    validate((Provider(id="codex", title="Codex", quota="pool"),))
