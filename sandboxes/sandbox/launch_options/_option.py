"""The shape of one Launch Option: plain frozen data that the parser, launcher and docs interpret."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from ._stages import Stage


@dataclass(frozen=True)
class EnvVar:
    """An environment variable the launcher sets while its option is active.

    Give a constant ``value``, an option name, or ``instance_name`` as its source.
    A variable that takes an option's value is left out when that value is empty.
    """

    name: str
    value: str | None = None
    option: str | None = None
    instance_name: bool = False


@dataclass(frozen=True)
class Tunnel:
    """An encrypted tunnel port taken from another option's value.

    ``rank`` orders the ports in the sandbox's ``encrypted_ports`` list. A port equal to
    ``skip_port`` is not tunneled (the XFCE desktop on the reserved web port rides the Cloudflare Tunnel).
    """

    option: str
    rank: int
    skip_port: int | None = None


@dataclass(frozen=True)
class DashboardControl:
    """How a Launch Option behaves in the Fresh Launch and Snapshot Launch dashboard dialogs (ADR 0166)."""

    label: str
    order: int
    fresh: Literal["editable", "hidden"] = "hidden"
    snapshot: Literal["editable", "readonly", "omitted"] = "readonly"
    fresh_default: bool | int | str | None = None
    fresh_scope: Literal["all", "repo", "standalone"] = "all"
    description: str = ""
    retained: bool = True
    applies_when: str | None = None
    min_value: int | None = None
    max_value: int | None = None
    placeholder: str | None = None
    inverted_label: bool = False
    secret: bool = False
    omit_when_hidden_in_fresh: bool = False
    # Sandbox Backends whose Fresh Launch dialog shows this control; empty means every backend.
    backends: tuple[str, ...] = ()
    # The Host Configuration key whose saved value this control falls back to, shown beside its default choice.
    host_default: str | None = None


@dataclass(frozen=True)
class LaunchOption:
    """One thing a Development Sandbox can be launched with (ADR 0150).

    ``name`` is the ``LaunchRequest`` field. ``env``, ``tunnel`` and ``hook`` are the effects the launcher
    applies when the option is active; ``hook`` names an effect a table cannot express (see ``_hooks.py``).
    ``requires`` lists options this one is an error without; ``conflicts`` lists options it cannot be combined
    with; ``implies`` lists options it turns on. ``match_rank`` marks a Sandbox Feature that a launch matches on
    and orders the names in its "does not provide" message; ``feature`` is its name when it is not ``name``.
    ``check_rank`` orders requirement errors when several apply (the lowest is reported first; the table order
    breaks ties). ``stage`` lists the startup stage scripts the option owns (see ``_stages.py``) and
    ``image_layers`` the optional image layers it adds (see ``shared.image``). ``doc`` is the wording of the CLI reference and ``doc_default`` its Default cell when that is
    not the plain default.
    """

    name: str
    flag: str
    kind: Literal["switch", "value"]
    default: Any
    help: str
    aliases: tuple[str, ...] = ()
    metavar: str | None = None
    type: type | None = None
    env: tuple[EnvVar, ...] = ()
    tunnel: Tunnel | None = None
    hook: str | None = None
    requires: tuple[str, ...] = ()
    requires_error: str | None = None
    conflicts: tuple[str, ...] = ()
    implies: tuple[str, ...] = ()
    match_rank: int | None = None
    feature: str | None = None
    # A value option that accepts only these (value, label) pairs; the CLI, the manifest and the dashboard select use them.
    choices: tuple[tuple[str, str], ...] = ()
    check_rank: int = 0
    stage: tuple[Stage, ...] = ()
    image_layers: tuple[str, ...] = ()
    doc: str = ""
    doc_default: str | None = None
    dashboard: DashboardControl | None = None

    @property
    def flags(self) -> tuple[str, ...]:
        return (self.flag, *self.aliases)

    @property
    def feature_name(self) -> str:
        return self.feature or self.name

    @property
    def doc_type(self) -> str:
        return "flag" if self.kind == "switch" else "integer" if self.type is int else "string"

    @property
    def matched(self) -> bool:
        return self.match_rank is not None


@dataclass(frozen=True)
class UnconditionalEffect:
    """Effects installed for every new Development Sandbox launch."""

    name: str
    env: tuple[EnvVar, ...] = ()
    tunnel_port: int | None = None
    hook: str | None = None
    stage: tuple[Stage, ...] = ()
    image_layers: tuple[str, ...] = ()
