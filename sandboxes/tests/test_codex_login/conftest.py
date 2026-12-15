"""Codex login fixtures: a real Sign-in store in a temporary directory, a controlled clock, and a scripted codex CLI."""

from __future__ import annotations

import os

import pytest

from codex_support import Clock, Recorder, run_now, write_fake_codex
from sandbox.codex_login._flow import CodexFlow
from sandbox.sign_ins import SignIns


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def signs(tmp_path, clock) -> SignIns:
    return SignIns(str(tmp_path / "factory.db"), clock=clock)


@pytest.fixture(autouse=True)
def fake_codex(tmp_path, monkeypatch):
    """Every test puts a scripted codex CLI first on PATH, so no test can start the real one.

    Returns a function that rewrites the script, e.g. ``fake_codex(mode="exit")``.
    """
    bin_dir = tmp_path / "codex-bin"
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setenv("OPENAI_API_KEY", "must-not-reach-the-cli")
    write_fake_codex(bin_dir)
    return lambda **options: write_fake_codex(bin_dir, **options)


@pytest.fixture
def codex_card(signs):
    """A Codex Provider Account with its first, unsigned Sign-in. Returns (account id, Sign-in id)."""
    account = signs.create_account("codex", "Work")
    return account["id"], account["sign_ins"][0]["id"]


@pytest.fixture
def recorder() -> Recorder:
    return Recorder()


@pytest.fixture
def deferred(recorder) -> CodexFlow:
    """The flow with a worker start that waits: ``recorder.run()`` plays the background thread."""
    return CodexFlow(start=recorder)


@pytest.fixture
def signing_in() -> CodexFlow:
    """The flow with a worker start that runs to the end inside ``begin``, like a thread that finishes at once."""
    return CodexFlow(start=run_now)
