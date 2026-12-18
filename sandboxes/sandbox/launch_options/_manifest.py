"""The structural Launch Options manifest served to the Factory Dashboard (ADR 0149 pattern, ADR 0150, ADR 0166).

Includes CLI/feature structure plus dashboard launch-dialog control visibility, labels, ordering and applicability.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from ._option import DashboardControl, LaunchOption
from ._table import LAUNCH_OPTIONS

DASHBOARD_MANIFEST_REL_PATH = Path("dashboard/packages/types/src/launch-options.json")


class DashboardControlManifest(BaseModel):
    label: str
    description: str
    order: int
    fresh: Literal["editable", "hidden"]
    snapshot: Literal["editable", "readonly", "omitted"]
    fresh_default: bool | int | str | None
    fresh_scope: Literal["all", "repo", "standalone"]
    retained: bool
    applies_when: str | None
    min_value: int | None
    max_value: int | None
    placeholder: str | None
    inverted_label: bool
    secret: bool
    omit_when_hidden_in_fresh: bool
    backends: list[str]
    host_default: str | None


class LaunchChoiceManifest(BaseModel):
    value: str
    label: str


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
    choices: list[LaunchChoiceManifest]
    dashboard: DashboardControlManifest


def _dashboard_entry(control: DashboardControl) -> DashboardControlManifest:
    return DashboardControlManifest(
        label=control.label,
        description=control.description,
        order=control.order,
        fresh=control.fresh,
        snapshot=control.snapshot,
        fresh_default=control.fresh_default,
        fresh_scope=control.fresh_scope,
        retained=control.retained,
        applies_when=control.applies_when,
        min_value=control.min_value,
        max_value=control.max_value,
        placeholder=control.placeholder,
        inverted_label=control.inverted_label,
        secret=control.secret,
        omit_when_hidden_in_fresh=control.omit_when_hidden_in_fresh,
        backends=list(control.backends),
        host_default=control.host_default,
    )


def _entry(option: LaunchOption) -> LaunchOptionManifest:
    assert option.dashboard is not None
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
        choices=[LaunchChoiceManifest(value=value, label=label) for value, label in option.choices],
        dashboard=_dashboard_entry(option.dashboard),
    )


def launch_option_manifest() -> list[LaunchOptionManifest]:
    """One entry per ``LAUNCH_OPTIONS`` row, in command-line order."""
    return [_entry(option) for option in LAUNCH_OPTIONS]


def render_dashboard_manifest_json() -> str:
    """Renders the canonical JSON projection consumed by the Factory Dashboard."""
    payload = [entry.model_dump() for entry in launch_option_manifest()]
    return json.dumps(payload, indent=2) + "\n"


def check_dashboard_manifest(repo_root: Path) -> str | None:
    """Returns a drift message when the checked-in dashboard JSON projection is missing or stale."""
    target = repo_root / DASHBOARD_MANIFEST_REL_PATH
    expected = render_dashboard_manifest_json()
    if not target.is_file():
        return f"{DASHBOARD_MANIFEST_REL_PATH}: missing-file (run python -m sandbox.launch_options)"
    current = target.read_text(encoding="utf-8")
    if current != expected:
        return f"{DASHBOARD_MANIFEST_REL_PATH}: stale (run python -m sandbox.launch_options)"
    return None


def write_dashboard_manifest(repo_root: Path) -> bool:
    """Writes the generated JSON projection to the dashboard types package; returns True if changed."""
    target = repo_root / DASHBOARD_MANIFEST_REL_PATH
    expected = render_dashboard_manifest_json()
    if target.is_file() and target.read_text(encoding="utf-8") == expected:
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(expected, encoding="utf-8")
    return True
