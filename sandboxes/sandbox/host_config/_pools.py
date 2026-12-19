"""The Sign-in working-Volume prefix a reader uses: the Host Configuration on a host, the environment elsewhere."""

import os
from collections.abc import Mapping

from ._launch import on_factory_host
from ._pool_prefix import DEFAULT_PREFIXES
from ._registry import REGISTRY
from ._service import HostConfig

# provider -> the first seed variable of its prefix key. The variable is only an import source and the CLI's input.
VARIABLES = {
    provider: REGISTRY.get(f"{provider}_pool_prefix").seed_env[0]
    for provider in DEFAULT_PREFIXES
}


def pool_prefix(provider: str, fallback: Mapping[str, str] | None = None) -> str:
    """The Sign-in working-Volume prefix. On a Factory Host or Local Factory a prefix is on by default (ADR 0130, decision 9).

    Elsewhere (a contributor's local CLI launch) the prefix exists only when the environment names one, so a launch
    with no Factory Backend to coordinate working copies keeps its local sign-in behavior.
    """
    if on_factory_host():
        return (HostConfig().resolve(f"{provider}_pool_prefix") or "").strip()
    return ((fallback if fallback is not None else os.environ).get(VARIABLES[provider]) or "").strip()
