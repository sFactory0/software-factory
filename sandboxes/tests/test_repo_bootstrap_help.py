"""``repo-bootstrap --help`` prints usage and installs nothing (issue #793)."""

import pytest

from shared import repo_bootstrap


@pytest.mark.parametrize("flag", ["--help", "-h"])
def test_help_prints_usage_without_running_any_install(monkeypatch, capsys, flag):
    def no_install(*args, **kwargs):
        raise AssertionError("--help must not run a dependency install")

    monkeypatch.setattr(repo_bootstrap, "run", no_install)
    assert repo_bootstrap.main([flag]) == 0
    out = capsys.readouterr().out
    assert out.startswith("usage: repo-bootstrap")
    assert "--include NAME" in out and "--directory PATH" in out


def test_help_wins_over_other_options(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(repo_bootstrap, "run", lambda *a, **k: pytest.fail("installed"))
    assert repo_bootstrap.main(["--directory", str(tmp_path), "--include", "python", "--help"]) == 0
    assert "usage: repo-bootstrap" in capsys.readouterr().out


def test_version_is_unchanged(capsys):
    assert repo_bootstrap.main(["--version"]) == 0
    assert capsys.readouterr().out == f"repo-bootstrap {repo_bootstrap.VERSION}\n"
