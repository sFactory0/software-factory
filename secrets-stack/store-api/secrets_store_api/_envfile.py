"""KEY=VALUE parsing and editing for env records.

Takes text only. The Factory's `sandbox.config.parse_env_file` also treats a one-line string as a path
and reads it, so it must not receive text that came from an operator or a request.
"""

from __future__ import annotations

import re

from secrets_store_api._schema import InvalidName

_VARIABLE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")


def parse(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        name, separator, value = line.partition("=")
        name = name.strip()
        if not separator or not name:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[name] = value
    return values


def variable_name(name: str) -> str:
    if not _VARIABLE.fullmatch(name):
        raise InvalidName("A variable name starts with a letter or underscore and uses letters, digits and underscores.")
    return name


def _render(value: str) -> str:
    """One line in the same quoting the Factory uses, so `parse` reads back the same value."""
    if "\n" in value or "\r" in value:
        raise InvalidName("A variable value is one line.")
    if not any(character in value for character in (" ", "\t", "#", "'", '"')):
        return value
    if "'" not in value:
        return f"'{value}'"
    if '"' not in value:
        return f'"{value}"'
    raise InvalidName("A variable value cannot hold both single and double quotes.")


def _assigns(line: str, name: str) -> bool:
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return False
    if stripped.startswith("export "):
        stripped = stripped[len("export ") :].lstrip()
    key, separator, _ = stripped.partition("=")
    return bool(separator) and key.strip() == name


def set_value(text: str, name: str, value: str) -> str:
    """Replace the variable's line in place (or append it), keeping every other line and comment."""
    variable_name(name)
    rendered = f"{name}={_render(value)}"
    output: list[str] = []
    written = False
    for line in text.splitlines():
        if _assigns(line, name):
            if not written:
                output.append(rendered)
                written = True
            continue
        output.append(line)
    if not written:
        output.append(rendered)
    return "\n".join(output) + "\n"


def remove_value(text: str, name: str) -> tuple[str, bool]:
    """Drop the variable's lines. Returns the new text and whether the variable was present."""
    variable_name(name)
    output: list[str] = []
    removed = False
    for line in text.splitlines():
        if _assigns(line, name):
            removed = True
            continue
        output.append(line)
    return ("\n".join(output) + "\n") if output else "", removed
