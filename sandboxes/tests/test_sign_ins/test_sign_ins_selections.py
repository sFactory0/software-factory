"""A launch's selections from request values, and the instance ids and homes its accounts use."""

import pytest

from sandbox.sign_ins import DEFAULT_INSTANCE_ID, NONE, account_home, instance_ids, slug, validate_selections

pytestmark = pytest.mark.slow_sandbox


def test_automatic_and_an_absent_value_are_the_same_selection_for_every_provider():
    raw = {"codex": "automatic", "claude": None, "antigravity": "automatic", "opencode": None}
    assert validate_selections(raw) == {"codex": None, "claude": None, "antigravity": None, "opencode": None}
    assert validate_selections(None) == {}
    assert validate_selections({}) == {}


def test_a_sign_in_id_stays_a_named_selection():
    assert validate_selections({"codex": "sign-in-7f3a"}) == {"codex": "sign-in-7f3a"}


def test_explicit_none_becomes_an_unambiguous_selection_value():
    assert validate_selections({"antigravity": "none", "opencode": "automatic"}) == {
        "antigravity": NONE, "opencode": None,
    }
    assert NONE != "none"


def test_a_list_of_accounts_becomes_a_tuple_in_the_order_it_was_given():
    assert validate_selections({"claude": ["acct-b", "acct-a"]}) == {"claude": ("acct-b", "acct-a")}


@pytest.mark.parametrize("raw", [
    {"bogus": "automatic"},
    {"codex": []},
    {"codex": ["acct-1", "acct-1"]},
    {"codex": ""},
    {"codex": "   "},
    {"codex": ["   "]},
    {"codex": 3},
    {"codex": True},
    {"codex": {"account": "acct-1"}},
    {"codex": ["acct-1", 3]},
    {"codex": ["acct-1", None]},
    ["codex"],
])
def test_a_value_that_is_not_automatic_a_sign_in_id_or_a_list_of_distinct_accounts_is_refused(raw):
    with pytest.raises(ValueError):
        validate_selections(raw)


def test_the_default_instance_ids_are_pinned():
    assert DEFAULT_INSTANCE_ID == {
        "antigravity": "antigravity", "codex": "codex", "claude": "claudeAgent", "opencode": "opencode",
    }


def test_the_primary_takes_the_default_id_and_other_accounts_are_named_from_their_account():
    assert instance_ids("codex", ["Anything at all"]) == ["codex"]
    assert instance_ids("codex", ["Work", "Personal Team"]) == ["codex", "codex-personal-team"]
    assert instance_ids("claude", ["Main", "Work!"]) == ["claudeAgent", "claudeAgent-work"]
    assert instance_ids("opencode", []) == []


def test_a_repeated_name_gets_a_numeric_suffix_and_an_id_is_never_reused():
    assert instance_ids("codex", ["Main", "Work", "work", "WORK!"]) == [
        "codex", "codex-work", "codex-work-2", "codex-work-3",
    ]
    # The third account's name would be "codex-work-2", which the second account's suffix already took.
    assert instance_ids("codex", ["Main", "Work", "Work", "Work 2"]) == [
        "codex", "codex-work", "codex-work-2", "codex-work-2-2",
    ]


@pytest.mark.parametrize(("name", "expected"), [
    ("Work", "work"),
    ("  Team   Lead ", "team-lead"),
    ("Sign-in #2", "sign-in-2"),
    ("Work!!", "work"),
    ("!!!", "account"),
    ("", "account"),
])
def test_slug_joins_the_lowercase_letters_and_digits_of_a_name_with_hyphens(name, expected):
    assert slug(name) == expected


def test_account_homes_are_numbered_from_the_default_home_and_a_negative_index_is_refused():
    assert account_home("/root/.codex-profile", 0) == "/root/.codex-profile"
    assert account_home("/root/.codex-profile", 1) == "/root/.codex-profile-2"
    assert account_home("/root/.codex-profile", 2) == "/root/.codex-profile-3"
    with pytest.raises(ValueError):
        account_home("/root/.codex-profile", -1)
