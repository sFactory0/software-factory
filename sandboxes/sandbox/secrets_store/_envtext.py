"""KEY=VALUE parsing for text that the Secrets Store returned or a sandbox wrote.

This reads text only. ``sandbox.config.parse_env_file`` also treats a one-line string as a path and
reads it, so a sandbox that writes a path into its own env file could make the Factory Host read a
host file. The rules match ``secrets_store_api._envfile.parse``, which a parity test pins.
"""

from __future__ import annotations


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
