"""What still uses a Modal Profile: the reasons its removal is blocked, each named for the operator."""

from typing import Any, Protocol


class Probe(Protocol):
    """Reads what Modal says about one profile. Raises when Modal cannot be asked, so a removal never goes ahead blind."""

    def running_sandboxes(self, name: str) -> int: ...

    def held_claims(self, store: Any, name: str) -> list[str]:
        """Descriptions such as ``Codex Sign-in working copy A held by sandbox-1`` for every working copy on the profile."""


class ModalProbe:
    """Read-only Modal calls, and the Factory Host's record of which working copies a profile still holds."""

    def running_sandboxes(self, name: str) -> int:
        from sandbox._sandbox_listing import list_raw_sandboxes
        from sandbox.profiles import get_client_for_profile, load_profiles_config

        environment = load_profiles_config().get(name, {}).get("environment")
        client = get_client_for_profile(name)
        # The App-scoped listing omits stopped Sandboxes; this count still counts only one that has not exited.
        return sum(1 for sb in list_raw_sandboxes(client, None, environment) if sb.poll() is None)

    def held_claims(self, store: Any, name: str) -> list[str]:
        from sandbox.sign_in_volumes import held_for_profile

        return held_for_profile(store.database, name)


def workspace_blockers(store: Any, name: str, default_name: str | None) -> list[str]:
    """Builder Workspaces (Factory Apps) on the profile; a workspace with no profile runs on the default one."""
    titles = [
        app.title for app in store.list_apps()
        if app.status != "failed" and (app.profile or default_name) == name
    ]
    if not titles:
        return []
    shown = ", ".join(f"“{title}”" for title in titles[:3]) + (f" and {len(titles) - 3} more" if len(titles) > 3 else "")
    return [f"{len(titles)} Builder Workspace{'s' if len(titles) > 1 else ''} ({shown})"]


def remote_blockers(store: Any, name: str, probe: Probe) -> list[str]:
    """Running sandboxes and working copies, read from Modal and the store. A failed read blocks removal rather than allowing it."""
    import modal

    blockers: list[str] = []
    try:
        running = probe.running_sandboxes(name)
        claims = probe.held_claims(store, name)
    except modal.exception.AuthError:
        # Modal no longer accepts this token, so nothing can be running or claimed through it any more.
        return []
    except Exception:
        # The exception may name the profile's credentials or a response body; say only that the check failed.
        return ["a check of its running sandboxes and Sign-in working copies that could not be completed (Modal was unavailable or rejected the token); replace the token or try again"]
    if running:
        blockers.append(f"{running} running sandbox{'es' if running > 1 else ''}")
    blockers.extend(f"Sign-in working copy: {claim}" for claim in claims)
    return blockers
