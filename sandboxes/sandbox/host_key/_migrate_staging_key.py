"""Migrate existing repository environment record store ``staging.env`` files to the Staging Key."""

from __future__ import annotations

import argparse
import os
import sys
from typing import Any, Callable

from sandbox.config_store import CentralConfigStore
from sandbox import env_store
from sandbox.environment_records._sandbox_guard import inside_sandbox
from sandbox.staging_env import (
    STAGING_ENV_NAME,
    StagingEnvConflict,
    StagingEnvError,
    staging_env_path,
    write_staging_env,
)

from ._repositories import store_repositories


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="modal-sandbox host migrate-staging-key",
        description="Re-encrypt existing staging.env files to the Staging Key. Defaults to a dry run.",
    )
    parser.add_argument("--apply", action="store_true", help="Write and verify files that need migration.")
    return parser


def _values(ciphertext: str, key: str, decrypt: Callable[..., str] | None) -> dict[str, str]:
    text = (decrypt or env_store.decrypt_sops_payload)(ciphertext, age_private_key=key, target_filename=STAGING_ENV_NAME)
    return env_store.parse_env_text(text)


def run_migration(
    *, store: CentralConfigStore, old_key: str | None, staging_key: str, apply: bool,
    decrypt: Callable[..., str] | None = None,
) -> int:
    """Inventory and optionally conditionally rewrite files; failures expose only repository/file/type."""
    try:
        repositories = store_repositories(store)
    except Exception as exc:  # noqa: BLE001 - keep store exceptions free of response bodies
        print(f"Migration stopped ({type(exc).__name__}).", file=sys.stderr)
        return 1

    counts = {"migrated": 0, "needs migration": 0, "cannot decrypt": 0}
    print("Staging Key migration (apply)." if apply else "Staging Key migration (dry run).")
    for repo, files in repositories.items():
        if STAGING_ENV_NAME not in files:
            continue
        path = staging_env_path(repo)
        try:
            stored = store.read(path)
            if stored is None:
                continue
            ciphertext = stored.content.decode("utf-8")
        except Exception as exc:  # noqa: BLE001 - response details can contain credentials
            print(f"Migration stopped at {repo}/{STAGING_ENV_NAME} ({type(exc).__name__}).", file=sys.stderr)
            return 1

        try:
            _values(ciphertext, staging_key, decrypt)
            state = "migrated"
        except Exception:
            try:
                if old_key is None:
                    raise ValueError("old key is missing")
                values = _values(ciphertext, old_key, decrypt)
                state = "needs migration"
            except Exception:
                state = "cannot decrypt"

        if state == "needs migration" and apply:
            try:
                write_staging_env(store, repo, values, expected_sha=stored.sha, age_key=staging_key)
                updated = store.read(path)
                if updated is None or _values(updated.content.decode("utf-8"), staging_key, decrypt) != values:
                    raise StagingEnvError("verification mismatch")
                state = "migrated"
            except StagingEnvConflict:
                print(f"Migration stopped at {repo}/{STAGING_ENV_NAME}: file changed since it was read; retry the command.",
                      file=sys.stderr)
                return 1
            except Exception as exc:  # noqa: BLE001 - never show SOPS stderr or response bodies
                print(f"Migration stopped at {repo}/{STAGING_ENV_NAME} ({type(exc).__name__}).", file=sys.stderr)
                return 1

        counts[state] += 1
        print(f"  {repo}  {STAGING_ENV_NAME}  {state}")
        if state == "cannot decrypt" and apply:
            print("Migration stopped because this file cannot be decrypted by either key.", file=sys.stderr)
            return 1

    print(", ".join(f"{count} {state}" for state, count in counts.items()))
    return 1 if counts["cannot decrypt"] else 0


def main(argv: list[str], **deps: Any) -> int:
    from sandbox import secrets_store

    if secrets_store.enabled():
        print("The Staging Key migration is retired: the Secrets Store holds staging.env under its own key (ADR 0241).")
        return 1
    return _run_main(argv, **deps)


def _run_main(argv: list[str], **deps: Any) -> int:
    args = create_parser().parse_args(argv)
    environ = deps.pop("environ", os.environ)
    if inside_sandbox(environ):
        print("This migration requires both keys and can run only on the Factory Host.", file=sys.stderr)
        return 1

    try:
        staging_key = deps.pop("staging_key", None)
        if staging_key is None:
            from sandbox.staging_env import resolve_staging_age_key

            staging_key, _recipient = resolve_staging_age_key()
    except Exception as exc:  # noqa: BLE001 - S7's missing-key message is safe and actionable
        if isinstance(exc, StagingEnvError):
            print(str(exc), file=sys.stderr)
        else:
            print(f"Staging Key could not be resolved ({type(exc).__name__}).", file=sys.stderr)
        return 1

    try:
        old_key = deps.pop("old_key", None)
        if old_key is None:
            old_key = env_store.resolve_age_key()
    except Exception as exc:  # noqa: BLE001 - old Host Configuration errors may contain values
        print(f"Old key could not be resolved ({type(exc).__name__}).", file=sys.stderr)
        return 1

    store = deps.pop("store", None)
    if store is None:
        try:
            from sandbox.environment_records._remote_store import open_project_record_store

            store = open_project_record_store()
        except Exception as exc:  # noqa: BLE001 - store setup errors may include private response text
            print(f"repository environment record store could not be opened ({type(exc).__name__}).", file=sys.stderr)
            return 1
    return run_migration(store=store, old_key=old_key, staging_key=staging_key, apply=args.apply, **deps)
