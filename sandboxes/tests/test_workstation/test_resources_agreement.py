"""The shell writers of a Workstation Context agree with the Python model on unknown launch resources (ADR 0148).

The Trusted Device installer and the Factory Host entrypoint write their context files as shell heredocs, so nothing
imports Resources there. These checks read each writer and compare it with what the model renders for a workstation
whose launch resources are unknown, so the two cannot drift apart silently.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from sandbox.workstation import Resources

INSTALLER = Path(__file__).parents[2] / "sandbox" / "trusted_devices" / "installer.sh"
ENTRYPOINT = Path(__file__).parents[2] / "t3-host" / "entrypoint.sh"


def _heredoc(text: str, opener: str) -> str:
    """The body of the heredoc that ``opener`` starts, up to its closing EOF line."""
    start = text.index(opener + "\n") + len(opener) + 1
    return text[start:text.index("\nEOF\n", start)]


def _document(body: str) -> dict:
    """The JSON a heredoc writes, with each shell variable replaced by a placeholder value."""
    filled = body.replace("$capabilities_json", '["docker"]')
    return json.loads(re.sub(r"\$[a-z_]+", "x", filled))


def test_the_installer_writes_the_unknown_resources_the_model_declares():
    text = INSTALLER.read_text(encoding="utf-8")
    body = _heredoc(text, 'cat >"$WORKSTATION_JSON" <<EOF')

    assert _document(body)["resources"] == Resources().document()


def test_the_factory_host_entrypoint_writes_the_unknown_resources_the_model_declares():
    text = ENTRYPOINT.read_text(encoding="utf-8")
    body = _heredoc(text, "cat >/etc/factory/workstation.json <<EOF")

    assert _document(body)["resources"] == Resources().document()


def test_the_markdown_writers_state_each_unknown_resource_line_the_model_renders():
    installer = _heredoc(INSTALLER.read_text(encoding="utf-8"), 'cat >"$WORKSTATION_MARKDOWN" <<EOF').splitlines()
    entrypoint = _heredoc(ENTRYPOINT.read_text(encoding="utf-8"), "cat >/etc/factory/workstation.md <<EOF").splitlines()

    for line in Resources().markdown_lines():
        assert line in installer
        assert line in entrypoint


def test_the_shell_writers_export_each_unknown_resource_variable_the_model_declares():
    for path in (INSTALLER, ENTRYPOINT):
        text = path.read_text(encoding="utf-8")
        for name, value in Resources().environment().items():
            assert f"export {name}={value}" in text, f"{path.name} does not export {name}={value}"
