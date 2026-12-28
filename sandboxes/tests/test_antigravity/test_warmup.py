"""Launch-time Antigravity model warm-up (ADR 0240): which account is queried, with which listed model, and what a failure does."""

import json
import subprocess
from unittest.mock import MagicMock

import pytest

from shared import antigravity_warmup as warmup
from sandbox.agent_config._core import normalize_legacy_writing_model
from sandbox.antigravity._warmup import warm_up_on_launch

pytestmark = pytest.mark.slow_sandbox

HYDROGEN = "gemini-4-hydrogen"
HELIUM = "gemini-helium"


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _t3_home(tmp_path, instances, caches):
    """A T3 home with the given provider instances and, per instance, the model slugs its cache lists."""
    home = tmp_path / "t3"
    _write(home / "userdata" / "settings.json", {"providerInstances": instances})
    for instance_id, slugs in caches.items():
        _write(home / "caches" / f"{instance_id}.json", {"models": [
            {"slug": slug, "isDefault": index == 0} for index, slug in enumerate(slugs)
        ]})
    return home


class FakeT3:
    """Scripted `t3` runner. A successful thread start refreshes the account's cache from `refresh_to`."""

    def __init__(self, home, refresh_to=None, fail=(), raise_for=()):
        self.home, self.refresh_to, self.fail, self.raise_for = home, refresh_to or {}, set(fail), set(raise_for)
        self.commands = []

    def __call__(self, command, **kwargs):
        self.commands.append(command)
        if command[:2] == ["t3", "thread"]:
            instance_id = command[command.index("--provider") + 1]
            if instance_id in self.raise_for:
                raise OSError("t3 missing")
            if instance_id in self.fail:
                return subprocess.CompletedProcess(command, 1, "", "query failed")
            if instance_id in self.refresh_to:
                _write(self.home / "caches" / f"{instance_id}.json", {"models": [
                    {"slug": slug, "isDefault": index == 0} for index, slug in enumerate(self.refresh_to[instance_id])
                ]})
        return subprocess.CompletedProcess(command, 0, "", "")


def _queries(fake):
    return [c for c in fake.commands if c[:3] == ["t3", "thread", "start"]]


@pytest.mark.parametrize(("listed", "expected"), [
    ([HYDROGEN, HELIUM], HELIUM),       # Helium listed: use it, even when Hydrogen is listed too
    ([HYDROGEN], HYDROGEN),             # Helium not listed yet: the account's own default
    ([], None),                         # no cached list: nothing safe to name
])
def test_warm_up_names_a_model_the_account_already_lists(listed, expected):
    models = [{"slug": slug, "isDefault": index == 0} for index, slug in enumerate(listed)]
    assert warmup._choose_slug(models) == expected


def test_no_antigravity_account_means_no_query_and_no_project(tmp_path):
    home = _t3_home(tmp_path, {"codex": {"driver": "codex", "enabled": True}}, {})
    fake = FakeT3(home)
    assert warmup.main(str(home), str(tmp_path / "warm"), fake) == {"accounts": []}
    assert fake.commands == []


def test_disabled_and_non_antigravity_instances_are_not_queried(tmp_path):
    home = _t3_home(
        tmp_path,
        {"antigravity": {"driver": "antigravity", "enabled": True},
         "antigravity-old": {"driver": "antigravity", "enabled": False},
         "codex": {"driver": "codex", "enabled": True}},
        {"antigravity": [HYDROGEN]},
    )
    fake = FakeT3(home, refresh_to={"antigravity": [HELIUM, HYDROGEN]})
    result = warmup.main(str(home), str(tmp_path / "warm"), fake)
    assert [row["instance"] for row in result["accounts"]] == ["antigravity"]
    assert [c[c.index("--provider") + 1] for c in _queries(fake)] == ["antigravity"]


def test_query_names_the_listed_default_and_reports_helium_once_the_list_refreshes(tmp_path):
    home = _t3_home(tmp_path, {"antigravity": {"driver": "antigravity", "enabled": True}}, {"antigravity": [HYDROGEN]})
    warm_dir = tmp_path / "warm"
    fake = FakeT3(home, refresh_to={"antigravity": [HELIUM, HYDROGEN]})
    result = warmup.main(str(home), str(warm_dir), fake)
    [query] = _queries(fake)
    assert query[query.index("--model") + 1] == HYDROGEN and query[query.index("--provider") + 1] == "antigravity"
    assert query[query.index("--option") + 1] == "thought_level=low"
    assert query[3] == str(warm_dir) and "--wait" in query and "--json" in query
    assert result["accounts"] == [{"instance": "antigravity", "ok": True, "helium_listed": True,
                                   "message": "query completed"}]
    assert ["git", "init", "-q", str(warm_dir)] in fake.commands  # the warm-up folder becomes a git repository
    assert any(c[:3] == ["t3", "project", "add"] and str(warm_dir) in c for c in fake.commands)


def test_one_failed_account_does_not_stop_the_others(tmp_path):
    home = _t3_home(
        tmp_path,
        {"antigravity": {"driver": "antigravity", "enabled": True},
         "antigravity-mgh": {"driver": "antigravity", "enabled": True}},
        {"antigravity": [HYDROGEN], "antigravity-mgh": [HYDROGEN]},
    )
    fake = FakeT3(home, refresh_to={"antigravity-mgh": [HELIUM, HYDROGEN]}, fail={"antigravity"})
    rows = {row["instance"]: row for row in warmup.main(str(home), str(tmp_path / "warm"), fake)["accounts"]}
    assert rows["antigravity"] == {"instance": "antigravity", "ok": False, "helium_listed": False,
                                   "message": "query exited with code 1"}
    assert rows["antigravity-mgh"]["ok"] is True and rows["antigravity-mgh"]["helium_listed"] is True


def test_a_missing_git_does_not_stop_the_queries(tmp_path):
    home = _t3_home(tmp_path, {"antigravity": {"driver": "antigravity", "enabled": True}}, {"antigravity": [HYDROGEN]})
    fake = FakeT3(home, refresh_to={"antigravity": [HELIUM, HYDROGEN]})

    def run_without_git(command, **kwargs):
        if command[0] == "git":
            raise OSError("git not installed")
        return fake(command, **kwargs)

    [row] = warmup.main(str(home), str(tmp_path / "warm"), run_without_git)["accounts"]
    assert row == {"instance": "antigravity", "ok": True, "helium_listed": True, "message": "query completed"}


def test_a_missing_t3_binary_is_reported_not_raised(tmp_path):
    home = _t3_home(tmp_path, {"antigravity": {"driver": "antigravity", "enabled": True}}, {"antigravity": [HYDROGEN]})
    fake = FakeT3(home, raise_for={"antigravity"})
    [row] = warmup.main(str(home), str(tmp_path / "warm"), fake)["accounts"]
    assert row["ok"] is False and row["helium_listed"] is False and "query did not run" in row["message"]


def test_an_account_with_no_cached_list_is_skipped_without_a_query(tmp_path):
    home = _t3_home(tmp_path, {"antigravity": {"driver": "antigravity", "enabled": True}}, {})
    fake = FakeT3(home)
    [row] = warmup.main(str(home), str(tmp_path / "warm"), fake)["accounts"]
    assert row == {"instance": "antigravity", "ok": False, "helium_listed": False,
                   "message": "no model list in the T3 cache yet"}
    assert _queries(fake) == []


def _sandbox(stdout="", raises=None):
    sandbox = MagicMock()
    if raises:
        sandbox.exec.side_effect = raises
    else:
        process = sandbox.exec.return_value
        process.stdout.read.return_value = stdout
        process.wait.return_value = 0
    return sandbox


def test_launch_hook_logs_how_many_accounts_list_helium_and_names_the_rest():
    output = json.dumps({"accounts": [
        {"instance": "antigravity", "ok": True, "helium_listed": True, "message": "query completed"},
        {"instance": "antigravity-mgh", "ok": True, "helium_listed": False, "message": "query completed"},
    ]})
    logs = []
    warm_up_on_launch(_sandbox(stdout=output + "\n"), logs.append)
    assert logs == ["✨ Antigravity model warm-up: gemini-helium listed on 1 of 2 accounts",
                    "⚠️ antigravity-mgh: query completed"]


def test_launch_hook_never_raises_when_the_sandbox_step_fails():
    logs = []
    warm_up_on_launch(_sandbox(raises=RuntimeError("sandbox gone")), logs.append)
    assert logs == ["⚠️ Antigravity model warm-up was not run: RuntimeError"]


def test_launch_hook_without_antigravity_accounts_says_so():
    logs = []
    warm_up_on_launch(_sandbox(stdout='{"accounts": []}\n'), logs.append)
    assert logs == ["ℹ️ Antigravity model warm-up: no enabled Antigravity account"]


@pytest.mark.parametrize(("saved", "effort", "expected_effort"), [
    ("antigravity-hydrogen", "high", "high"),           # saved Hydrogen keeps the saved effort
    ("antigravity-hydrogen-low", None, "low"),          # the retired -low id maps to Helium at low effort
])
def test_saved_hydrogen_writing_model_normalizes_to_helium(saved, effort, expected_effort):
    entries = [{"id": "antigravity-helium"}, {"id": "codex-luna"}]
    cfg = {"selected": saved, **({"effort": effort} if effort else {})}
    assert normalize_legacy_writing_model(cfg, entries) == {"selected": "antigravity-helium", "effort": expected_effort}


def test_helium_selection_is_not_rewritten():
    cfg = {"selected": "antigravity-helium", "effort": "low"}
    assert normalize_legacy_writing_model(cfg, [{"id": "antigravity-helium"}]) == cfg
