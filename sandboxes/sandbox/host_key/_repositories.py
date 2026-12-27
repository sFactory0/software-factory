"""List repository environment record store files grouped by repository under ``env/``."""

from __future__ import annotations

from sandbox.config_store import CentralConfigStore


def store_repositories(store: CentralConfigStore) -> dict[str, list[str]]:
    """Return environment file names by repository, hiding unsafe store error details."""
    repositories: dict[str, set[str]] = {}
    try:
        for entry in store.list_tree():
            path = str(entry.get("path", ""))
            parts = path.split("/")
            if len(parts) >= 3 and parts[0] == "env" and entry.get("type") == "blob":
                repositories.setdefault(parts[1], set()).add("/".join(parts[2:]))
    except Exception as exc:  # noqa: BLE001 - API errors can contain file content
        raise RuntimeError(f"repository environment record store could not be inspected ({type(exc).__name__}).") from None
    return {repo: sorted(files) for repo, files in sorted(repositories.items())}
