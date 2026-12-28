from __future__ import annotations

import subprocess
from pathlib import Path

from sandbox.openshell import _scripts
import pytest

pytestmark = pytest.mark.slow_sandbox


def _harness(tmp_path: Path, *, list_answers: list[str]) -> tuple[dict[str, str], Path]:
    home = tmp_path / "home"
    bin_dir = tmp_path / "bin"
    state = tmp_path / "state"
    home.mkdir()
    bin_dir.mkdir()
    state.mkdir()
    answers = state / "answers"
    answers.write_text("\n".join(list_answers) + "\n", encoding="utf-8")
    (state / "calls").write_text("", encoding="utf-8")
    (bin_dir / "openshell").write_text(
        """#!/bin/bash
echo "openshell $*" >> "$STATE/calls"
if [ "$1" = sandbox ] && [ "$2" = list ]; then
  answer="$(head -n 1 "$STATE/answers")"
  tail -n +2 "$STATE/answers" > "$STATE/answers.tmp"; mv "$STATE/answers.tmp" "$STATE/answers"
  [ -n "$answer" ] && echo "$answer"
fi
exit 0
""",
        encoding="utf-8",
    )
    (bin_dir / "pkill").write_text('#!/bin/bash\necho "pkill $*" >> "$STATE/calls"\n', encoding="utf-8")
    (bin_dir / "sleep").write_text('#!/bin/bash\necho "sleep $*" >> "$STATE/calls"\n', encoding="utf-8")
    for name in ("openshell", "pkill", "sleep"):
        (bin_dir / name).chmod(0o755)
    forward = home / ".cache" / "software-factory" / "openshell-forwards"
    forward.mkdir(parents=True)
    (forward / "box-1.pid").write_text("999999\n", encoding="utf-8")
    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "HOME": str(home),
        "STATE": str(state),
    }
    return env, state


def test_cleanup_kills_create_and_retries_until_the_sandbox_is_gone(tmp_path):
    env, state = _harness(tmp_path, list_answers=["box-1", ""])
    script = _scripts.cleanup(name="box-1", port=18001)

    completed = subprocess.run(["bash", "-c", script], check=False, env=env, capture_output=True, text=True, timeout=30)

    assert completed.returncode == 0
    assert "box-1 removed" in completed.stdout
    calls = (state / "calls").read_text(encoding="utf-8").splitlines()
    assert any('pkill -f [o]penshell sandbox create --name box-1' in call for call in calls)
    assert calls.count("openshell sandbox delete box-1") == 2
    assert not (tmp_path / "home" / ".cache" / "software-factory" / "openshell-forwards" / "box-1.pid").exists()


def test_cleanup_reports_a_sandbox_that_survives_every_attempt(tmp_path):
    env, state = _harness(tmp_path, list_answers=["box-1"] * 20)
    script = _scripts.cleanup(name="box-1", port=18001)

    completed = subprocess.run(["bash", "-c", script], check=False, env=env, capture_output=True, text=True, timeout=30)

    assert completed.returncode == 1
    assert "still present" in completed.stderr
    calls = (state / "calls").read_text(encoding="utf-8").splitlines()
    assert calls.count("openshell sandbox delete box-1") == 15
