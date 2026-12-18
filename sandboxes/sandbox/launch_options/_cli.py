"""The Launch Options on the command line: parser arguments from the table, and values read back from the arguments."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Mapping, Sequence
import sys
from typing import Any
import weakref

from ._table import LAUNCH_OPTIONS

_EXPLICIT_FIELDS: dict[int, frozenset[str]] = {}


class LaunchArgumentParser(argparse.ArgumentParser):
    """ArgumentParser that also records which flags were explicitly supplied without altering ``vars(args)``."""

    def __init__(
        self,
        *args: Any,
        suppress_parser_factory: Callable[[], argparse.ArgumentParser] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self._suppress_parser_factory = suppress_parser_factory

    def parse_known_args(
        self,
        args: Sequence[str] | None = None,
        namespace: argparse.Namespace | None = None,
    ) -> tuple[argparse.Namespace, list[str]]:
        raw_args = list(sys.argv[1:] if args is None else args)
        result, rest = super().parse_known_args(raw_args, namespace)
        if self._suppress_parser_factory is not None and namespace is None:
            shadow = self._suppress_parser_factory()
            shadow_ns, _ = shadow.parse_known_args(raw_args)
            key = id(result)
            _EXPLICIT_FIELDS[key] = frozenset(vars(shadow_ns))
            weakref.finalize(result, _EXPLICIT_FIELDS.pop, key, None)
        return result, rest


def explicit_cli_fields(namespace: argparse.Namespace) -> frozenset[str] | None:
    """Returns the set of option dests explicitly provided when ``namespace`` was parsed, or None if unknown."""
    return _EXPLICIT_FIELDS.get(id(namespace))


def add_launch_arguments(
    parser: argparse.ArgumentParser,
    after: Mapping[str, Callable[[argparse.ArgumentParser], None]] | None = None,
    *,
    suppress_defaults: bool = False,
) -> None:
    """Adds one argument per Launch Option, in table order.

    ``after`` maps an option name to a function that adds written, non-launch arguments right after it,
    so ``--help`` keeps its order.
    """
    for option in LAUNCH_OPTIONS:
        kwargs: dict[str, Any] = {"dest": option.name, "help": option.help}
        if option.kind == "switch":
            kwargs["action"] = "store_true"
            if suppress_defaults:
                kwargs["default"] = argparse.SUPPRESS
        else:
            kwargs.update(
                default=argparse.SUPPRESS if suppress_defaults else option.default,
                type=option.type,
                metavar=option.metavar,
                choices=[value for value, _ in option.choices] or None,
            )
        parser.add_argument(*option.flags, **kwargs)
        if after and option.name in after:
            after[option.name](parser)


def launch_values(source: Any) -> dict[str, Any]:
    """Every Launch Option's value read from parsed arguments or a payload; an absent attribute is the default."""
    return {option.name: getattr(source, option.name, option.default) for option in LAUNCH_OPTIONS}
