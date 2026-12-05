"""The structural Launch Options manifest served to the Factory Dashboard (ADR 0149 pattern, ADR 0150).

Only facts the dashboard may act on: the request field, the CLI flag, the kind and default, the one-line
help, and the requirement/match relationships. UI copy stays in the dashboard.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from ._option import LaunchOption
from ._table import LAUNCH_OPTIONS


class LaunchOptionManifest(BaseModel):
    name: str
    flag: str
    aliases: list[str]
    kind: Literal["switch", "value"]
    default: bool | int | str | None
    help: str
    value_type: Literal["flag", "integer", "string"]
    matched: bool
    feature: str | None
    feature_rank: int | None
    requires: list[str]
    implies: list[str]
    conflicts: list[str]


def _entry(option: LaunchOption) -> LaunchOptionManifest:
    return LaunchOptionManifest(
        name=option.name,
        flag=option.flag,
        aliases=list(option.aliases),
        kind=option.kind,
        default=option.default,
        help=option.help,
        value_type=option.doc_type,
        matched=option.matched,
        feature=option.feature_name if option.matched else None,
        feature_rank=option.match_rank,
        requires=list(option.requires),
        implies=list(option.implies),
        conflicts=list(option.conflicts),
    )


def launch_option_manifest() -> list[LaunchOptionManifest]:
    """One entry per ``LAUNCH_OPTIONS`` row, in command-line order."""
    return [_entry(option) for option in LAUNCH_OPTIONS]
