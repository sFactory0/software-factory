"""Run a Python module with a host-service release's runtime environment (ADR 0248).

Invoked by remote host-service commands over strict SSH: the `.env` stays on the Factory Host,
loads into this process only, and the target module runs unchanged with its arguments.
"""

from __future__ import annotations

import argparse
import os
import runpy
import sys
from typing import Sequence

from sandbox.config import parse_env_file


def _parse(argv: Sequence[str] | None) -> tuple[str, str, list[str]]:
    parser = argparse.ArgumentParser(prog="sandbox.host_service._runtime")
    parser.add_argument("--env-file", required=True)
    parser.add_argument("--module", required=True)
    parser.add_argument("target", nargs=argparse.REMAINDER)
    args = parser.parse_args(list(argv) if argv is not None else None)
    target = list(args.target)
    if target[:1] == ["--"]:
        target = target[1:]
    return args.env_file, args.module, target


def main(argv: Sequence[str] | None = None) -> int:
    env_file, module, target = _parse(argv)
    values = parse_env_file(env_file)
    if not values:
        raise SystemExit(f"Host service environment file is missing or empty: {env_file}")
    os.environ.update(values)
    sys.argv = [module, *target]
    runpy.run_module(module, run_name="__main__", alter_sys=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
