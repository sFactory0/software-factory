"""Read-only environment names for the Projects page (ADR 0182).

The Factory Host holds both age keys, so it can decrypt a project's environment files only to display
variable names. Values are never returned: every entry carries the same fixed mask. A file that cannot be
read yields its names-free entry and a type-only error, never a secret or a response body.
"""

from __future__ import annotations

from typing import Any

from sandbox.projects._manifest import validate_repo_name

MASK = "\u2022" * 8
_ENV_FILES = ("default.env", "staging.env")


def _display_names(repo: str, name: str, store: Any) -> list[str]:
    from sandbox.env_store import decrypt_sops_payload, parse_env_text, resolve_age_key

    stored = store.read(f"env/{repo}/{name}")
    if stored is None:
        return []
    ciphertext = stored.content.decode("utf-8")
    if name == "staging.env":
        from sandbox.staging_env import read_staging_env

        return sorted(read_staging_env(store, repo).values)
    from sandbox import secrets_store

    if secrets_store.enabled():
        # The Secrets Store holds plain text: names only leave this function (ADR 0241).
        from sandbox.secrets_store._envtext import parse as parse_text

        return sorted(parse_text(ciphertext))
    key = resolve_age_key()
    plaintext = decrypt_sops_payload(
        ciphertext, age_private_key=key, target_filename=name
    )
    return sorted(parse_env_text(plaintext))


def project_environments(repo: str, store: Any) -> list[dict[str, Any]]:
    """Variable names and masked values for the project's Local and Staging environments."""
    clean = validate_repo_name(repo)
    environments: list[dict[str, Any]] = []
    for name in _ENV_FILES:
        try:
            names = _display_names(clean, name, store)
        except Exception as exc:  # noqa: BLE001 - decryption errors may echo secret material
            environments.append(
                {
                    "name": name,
                    "variables": [],
                    "error": f"Could not read {name} ({type(exc).__name__}).",
                }
            )
            continue
        if not names and store.read(f"env/{clean}/{name}") is None:
            continue
        environments.append(
            {
                "name": name,
                "variables": [{"name": key, "masked_value": MASK} for key in names],
                "error": None,
            }
        )
    return environments


__all__ = ["MASK", "project_environments"]
