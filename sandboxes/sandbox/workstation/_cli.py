"""`modal-sandbox workstation` prints the Workstation Context for this session."""

from __future__ import annotations

import argparse
import json
import sys

from ._inject import context_files


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="modal-sandbox workstation",
        description="Show where this agent session runs, how it is isolated, and what it can do.",
    )
    parser.add_argument("--json", action="store_true", help="Print the machine-readable document.")
    parser.add_argument(
        "--write", metavar="DIRECTORY", help="Write workstation.json and workstation.md into DIRECTORY."
    )
    args = parser.parse_args(argv)

    from ._context import detect

    context = detect()
    if args.write:
        from pathlib import Path

        directory = Path(args.write).expanduser()
        directory.mkdir(parents=True, exist_ok=True)
        for remote, text in context_files(context).items():
            (directory / Path(remote).name).write_text(text, encoding="utf-8")
    if args.json:
        print(json.dumps(context.document(), indent=2, sort_keys=True))
    else:
        sys.stdout.write(context.markdown())
    return 0
