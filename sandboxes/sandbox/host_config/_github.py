"""The runtime GitHub Organization Connection resolved from the App connection (ADR 0130, 0202, 0219).

The deployment copies of ``GH_TOKEN`` and ``GH_ORG_NAME`` stay in the Bootstrap Configuration for the
contributor/fork deployment path; the Official Release Channel and the runtime use no PAT. On a Factory Host
the runtime token is a short-lived installation token minted from the saved GitHub App connection.
"""

from collections.abc import MutableMapping


def github_token() -> str | None:
    """A short-lived runtime installation token, or ``None`` when no GitHub Organization Connection exists."""
    from sandbox.github_app._runtime import runtime_token_or_none

    return runtime_token_or_none()


def github_org() -> str | None:
    from sandbox.github_app._runtime import connected_organization

    return connected_organization()


def overlay_github(env: MutableMapping[str, str]) -> MutableMapping[str, str]:
    """On a Factory Host, expose the connected organization and never pass a broad runtime token into launches."""
    from ._launch import on_factory_host

    if not on_factory_host():
        return env
    org = github_org()
    if org:
        env["GH_ORG_NAME"] = org
    else:
        env.pop("GH_ORG_NAME", None)
    for variable in ("GH_TOKEN", "GITHUB_TOKEN", "GH_ORG"):
        env.pop(variable, None)
    return env
