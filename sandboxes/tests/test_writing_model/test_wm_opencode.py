"""The OpenCode CLI adapter's failures, output parsing, and binary resolution."""

import json
import subprocess
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from sandbox.writing_model import WritingModelUnavailable
from sandbox.writing_model import _opencode


def test_extract_text_joins_assistant_chunks_and_skips_other_lines():
    stdout = "\n".join([
        json.dumps({"type": "step_start"}),
        "not json",
        json.dumps({"type": "text", "part": {"type": "text", "text": "Hello "}}),
        json.dumps({"type": "reasoning", "part": {"type": "text", "text": "hidden"}}),
        json.dumps({"type": "text", "part": {"type": "reasoning"}}),
        json.dumps({"type": "text", "part": {"type": "text", "text": "world"}}),
    ])
    assert _opencode.extract_text(stdout) == "Hello world"
    assert _opencode.extract_text("") == ""


@pytest.mark.parametrize("failure, match", [
    (subprocess.TimeoutExpired("opencode", 45), "timed out"),
    (SimpleNamespace(returncode=1, stdout="", stderr="private diagnostic"), "is unavailable"),
    (SimpleNamespace(returncode=0, stdout="", stderr=""), "returned no text"),
])
def test_run_opencode_maps_cli_failures_to_fixed_text(failure, match):
    def run(*args, **kwargs):
        if isinstance(failure, Exception):
            raise failure
        return failure

    with patch("sandbox.writing_model._opencode.resolve_opencode_binary", return_value="opencode"), \
         patch("sandbox.writing_model._opencode.subprocess.run", run):
        with pytest.raises(WritingModelUnavailable, match=match) as caught:
            _opencode.run_opencode("opencode/free-model", "prompt")

    assert "private diagnostic" not in str(caught.value)


def test_resolve_opencode_binary_accepts_an_explicit_executable_or_reports_absence(tmp_path):
    binary = tmp_path / "opencode"
    binary.write_text("#!/bin/sh\n")
    binary.chmod(0o700)
    assert _opencode.resolve_opencode_binary(str(binary)) == str(binary)

    with patch.object(_opencode.shutil, "which", return_value=None), \
         patch.object(_opencode.os, "access", return_value=False), \
         patch.object(_opencode.Path, "is_file", return_value=False):
        with pytest.raises(WritingModelUnavailable, match="not installed"):
            _opencode.resolve_opencode_binary("/missing/opencode")
