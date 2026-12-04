"""``modal-sandbox host pin``: show the Factory Host's SSH keys, write nothing until the operator confirms.

The keys are fetched without being trusted. Confirmation is interactive (type ``yes``) or ``--confirm SHA256:...``,
which must equal a fingerprint that was just fetched (the same idea as ``projects compare file --confirm``). Only
confirmed public keys are stored, in the Central Config Store, then copied to the local ``known_hosts``.
"""

from __future__ import annotations

import argparse
import hmac
import sys
from typing import Any, Callable

from sandbox.config import parse_env_file, resolve_factory_root
from sandbox.config_store import ConfigStoreError

from . import _store
from ._known_hosts import host_pattern, known_hosts_path, lines_for, merged_text, write_local, fingerprint
from ._scan import ScanError, ScannedKey, scan_host_keys

_PREFERRED = "ssh-ed25519"


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="modal-sandbox host",
        description="Manage trust in the Factory Host's SSH key.",
    )
    commands = parser.add_subparsers(dest="command", metavar="<command>")
    pin = commands.add_parser(
        "pin",
        help="Fetch the Factory Host's SSH host keys, show their fingerprints and pin them once you confirm.",
        description=(
            "Fetches the public SSH host keys of the Factory Host (RESOURCE_PLANE_SSH_HOST and _PORT) without trusting "
            "them and prints each one's SHA256 fingerprint. Nothing is written until you confirm. The confirmed keys "
            "are stored in the Central Config Store, so every machine and sandbox gets them without asking again."
        ),
    )
    pin.add_argument(
        "--confirm", metavar="SHA256:FINGERPRINT", action="append", default=None,
        help="Confirm without a prompt: pin the key(s) whose fingerprint this equals. It must equal a fingerprint "
             "fetched by this run; repeat it to pin several keys.")
    pin.add_argument("--timeout", type=int, default=10, metavar="SECONDS", help="Key scan timeout (default: 10).")
    migrate = commands.add_parser(
        "migrate-staging-key",
        help="Re-encrypt existing staging.env files to the Staging Key (dry run by default).",
    )
    migrate.add_argument("--apply", action="store_true", help="Write and verify files that need migration.")
    return parser


def _print_keys(host: str, port: int, keys: list[ScannedKey], pinned: list[tuple[str, str]], *, stream: Any) -> None:
    print(f"SSH host keys offered by the Factory Host {host}:{port} (fetched now, NOT yet trusted):", file=stream)
    for key in keys:
        print(f"  {key.key_type:<22} {key.fingerprint}", file=stream)
    if pinned:
        print("Currently pinned for this host:", file=stream)
        for kind, key in pinned:
            print(f"  {kind:<22} {fingerprint(key)}", file=stream)
    print("These keys came over the network and could belong to someone in the middle. Compare a fingerprint with one "
          "you get another way before you confirm (for example `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` on "
          "the host, or the provider's console).", file=stream)


def _normalize(value: str) -> str:
    text = value.strip()
    return text if text.startswith("SHA256:") else f"SHA256:{text}"


def _selected(keys: list[ScannedKey], confirms: list[str]) -> tuple[list[ScannedKey], list[str]]:
    """The fetched keys whose fingerprint was confirmed, and the confirmations that matched none of them."""
    wanted = [_normalize(value) for value in confirms]
    chosen = [key for key in keys if any(hmac.compare_digest(key.fingerprint, want) for want in wanted)]
    unmatched = [want for want in wanted if not any(hmac.compare_digest(key.fingerprint, want) for key in keys)]
    return chosen, unmatched


def _next_command(keys: list[ScannedKey]) -> str:
    best = next((key for key in keys if key.key_type == _PREFERRED), keys[0])
    return f"modal-sandbox host pin --confirm {best.fingerprint}"


def run_pin(
    args: argparse.Namespace,
    *,
    resolve_config: Callable[[], Any] | None = None,
    scan: Callable[..., list[ScannedKey]] = scan_host_keys,
    open_store: Callable[[], Any] | None = None,
    interactive: Callable[[], bool] | None = None,
    prompt: Callable[[str], str] = input,
) -> int:
    err = sys.stderr
    try:
        config = (resolve_config or _resolve_config)()
    except (ValueError, OSError) as exc:
        print(f"❌ Cannot find the Factory Host to pin: {exc}", file=err)
        return 1
    host, port = config.host, int(config.port)
    try:
        store = (open_store or _store.open_store)()
        existing = _store.read_text(store)
    except _store.StoreNotConfigured as exc:
        print(f"❌ Cannot reach the Central Config Store: {exc}. Nothing was pinned.", file=err)
        return 1
    except ConfigStoreError as exc:
        print(f"❌ Cannot reach the Central Config Store ({exc}). Nothing was pinned.", file=err)
        return 1
    try:
        keys = scan(host, port, args.timeout)
    except ScanError as exc:
        print(f"❌ {exc} Nothing was pinned.", file=err)
        return 1
    _print_keys(host, port, keys, lines_for(existing or "", host, port), stream=sys.stdout)

    if args.confirm:
        chosen, unmatched = _selected(keys, args.confirm)
        if unmatched or not chosen:
            print("❌ --confirm does not equal any fingerprint fetched just now, so nothing was written. "
                  "Read the fingerprints above and confirm one of them.", file=err)
            return 1
    elif (interactive or sys.stdin.isatty)():
        try:
            answer = prompt('Type "yes" to pin all the keys listed above, anything else to stop: ')
        except EOFError:
            answer = ""
        if answer.strip() != "yes":
            print("Nothing was written.")
            return 1
        chosen = keys
    else:
        print("\nNothing was written: this is not an interactive terminal and no --confirm was given. After you have "
              f"checked a fingerprint, pin that key with:\n  {_next_command(keys)}", file=err)
        return 2

    updated = merged_text(existing or "", host, port, [(key.key_type, key.key) for key in chosen])
    try:
        if updated == existing:
            print(f"Already pinned in the Central Config Store ({_store.STORE_PATH}); nothing to change there.")
        else:
            _store.write_text(store, updated, f"chore(factory-host): pin SSH host key of {host_pattern(host, port)}")
            print(f"Stored {len(chosen)} public key(s) in the Central Config Store ({_store.STORE_PATH}).")
    except ConfigStoreError as exc:
        print(f"❌ The Central Config Store did not accept the pin ({exc}). Nothing was changed on this machine.", file=err)
        return 1
    try:
        write_local(updated)
    except OSError as exc:
        print(f"⚠ The pin is stored, but this machine's copy could not be written ({type(exc).__name__}); "
              "the next SSH command will copy it from the store.", file=err)
        return 0
    for key in chosen:
        print(f"  pinned {key.key_type:<22} {key.fingerprint}")
    print(f"Local copy: {known_hosts_path()} (mode 0600). Every machine and sandbox now gets this pin from the store.")
    return 0


def _resolve_config() -> Any:
    from sandbox.infra_deploy import resolve_vps_ssh_config

    root = resolve_factory_root()
    return resolve_vps_ssh_config(dotenv=parse_env_file(root / ".env") if (root / ".env").is_file() else {})


def main(argv: list[str], **deps: Any) -> int:
    parser = create_parser()
    args = parser.parse_args(argv)
    if args.command == "migrate-staging-key":
        from ._migrate_staging_key import main as migrate_main

        return migrate_main(["--apply"] if args.apply else [], **deps)
    if args.command != "pin":
        parser.print_help(sys.stderr)
        return 2
    return run_pin(args, **deps)
