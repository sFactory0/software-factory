"""Central Config Store environment vault resolver module.

Retrieves and decrypts target repository secrets from the private
github.com/${GH_ORG_NAME}/config repository (under env/<repo>/) host-side for
injection into Modal sandboxes.
"""

from __future__ import annotations

import base64
from collections.abc import Mapping
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any
import warnings

from sandbox.config_store import CentralConfigStore, DEFAULT_CONFIG_REPO
from sandbox.staging_env import is_staging_env_name

DEFAULT_KEY_FILE = Path.home() / ".config" / "sops" / "age" / "keys.txt"
DEFAULT_VAULT_REPO = DEFAULT_CONFIG_REPO
ENV_STORE_PREFIX = "env"
SOPS_SUPPORTED_EXTENSIONS = {".env", ".json", ".yaml", ".yml", ".ini"}

def get_file_extension(filename: str | Path) -> str:
    """Returns lowercased suffix or .env if file is named .env."""
    name = Path(filename).name
    return ".env" if name == ".env" else Path(filename).suffix.lower()

def is_sops_supported_format(filename: str | Path) -> bool:
    """Checks whether the filename extension is recognized by SOPS."""
    return get_file_extension(filename) in SOPS_SUPPORTED_EXTENSIONS

def parse_env_text(raw_text: str) -> dict[str, str]:
    """Parses .env string content into a dictionary of key-value pairs."""
    from sandbox.config import parse_env_file
    return parse_env_file(raw_text)

def serialize_env_dict(env_dict: dict[str, str]) -> str:
    """Serializes a dictionary of environment variables into a .env string."""
    lines: list[str] = []
    for k, v in env_dict.items():
        if any(c in v for c in (" ", "\t", "\n", "#", "'", '"')):
            if "'" not in v:
                val = f"'{v}'"
            elif '"' not in v:
                val = f'"{v}"'
            else:
                # Python 3.11 forbids a backslash inside an f-string expression.
                val = "'" + v.replace("'", "'\\''") + "'"
            lines.append(f"{k}={val}")
        else:
            lines.append(f"{k}={v}")
    return "\n".join(lines) + ("\n" if lines else "")

def is_encrypted_sops_payload(raw_text: str) -> bool:
    """Checks if text appears to be a SOPS-encrypted file or JSON/YAML manifest."""
    indicators = ("sops:", "ENC[AES", "ENC[", '"sops":', "mac: ENC")
    return any(ind in raw_text for ind in indicators)

def parse_env_map(raw_text: str) -> list[tuple[str, str]]:
    """Parses plaintext env.map content returning a list of (src_rel, dest_rel) tuples."""
    if is_encrypted_sops_payload(raw_text):
        warnings.warn("env.map is encrypted with SOPS. env.map must be a plaintext manifest. Skipping decryption.", UserWarning, stacklevel=2)
        return []
    mappings: list[tuple[str, str]] = []
    for line in raw_text.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            src, dest = line.split("=", 1)
            s, d = src.strip(), dest.strip().lstrip("/")
            if s and d:
                mappings.append((s, d))
    return mappings

def env_map_without_staging(raw_text: str) -> str:
    """Drops env.map lines that name the staging file (ADR 0136); delivery never lists Staging Credentials."""
    kept = [ln for ln in raw_text.splitlines()
            if ln.strip().startswith("#") or "=" not in ln or not is_staging_env_name(ln.split("=", 1)[0].strip())]
    return "\n".join(kept) + "\n"

def update_env_map_content(raw_text: str | None, src_name: str, dest_rel_path: str) -> str:
    """Updates or appends a mapping in env.map content, ensuring uniqueness by src_name."""
    lines, found, clean_dest = [], False, dest_rel_path.strip().lstrip("/")
    if raw_text:
        for line in raw_text.splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and "=" in line:
                s, _ = line.split("=", 1)
                if s.strip() == src_name:
                    lines.append(f"{src_name} = {clean_dest}")
                    found = True
                    continue
            lines.append(line)
    if not found:
        lines.append(f"{src_name} = {clean_dest}")
    return "\n".join(lines).strip() + "\n"

def resolve_gh_token(explicit_token: str | None = None, extra: Mapping[str, str] | None = None) -> str | None:
    """Resolves the GitHub token from an explicit argument, then the saved token on a Factory Host or Local Factory.

    Off the host the order is env (GH_TOKEN/GITHUB_TOKEN), then ``extra`` (a parsed .env), then the gh CLI. On the host
    the store is authoritative: a stale environment value or an unrelated gh login never replaces a removed token.
    """
    if explicit_token and explicit_token.strip():
        return explicit_token.strip()
    from sandbox import host_config

    if host_config.on_factory_host():
        return host_config.github_token()
    extra = extra or {}
    from_env = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or extra.get("GH_TOKEN") or extra.get("GITHUB_TOKEN")
    if from_env and from_env.strip():
        return from_env.strip()
    if shutil.which("gh"):
        try:
            res = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, check=False)
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip()
        except Exception:
            pass
    return None

def resolve_gh_org(explicit_org: str | None = None, extra: Mapping[str, str] | None = None) -> str | None:
    """Resolves the GitHub organization from an explicit argument, then the saved one on a Factory Host or Local Factory.

    Off the host the order is env (GH_ORG_NAME/GH_ORG), then ``extra`` (a parsed .env).
    """
    if explicit_org and explicit_org.strip():
        return explicit_org.strip()
    from sandbox import host_config

    if host_config.on_factory_host():
        return host_config.github_org()
    extra = extra or {}
    found = os.environ.get("GH_ORG_NAME") or os.environ.get("GH_ORG") or extra.get("GH_ORG_NAME") or extra.get("GH_ORG")
    return found.strip() if found and found.strip() else None

def resolve_age_key(explicit_key: str | None = None) -> str | None:
    """Resolves the configuration-store decryption key from an explicit argument, then the saved one on a Factory Host.

    On a Factory Host or Local Factory the store is authoritative (a stale environment value never replaces a removed
    key); elsewhere the order is AGE_PRIVATE_KEY, then SOPS_AGE_KEY.
    """
    if explicit_key and explicit_key.strip():
        return explicit_key.strip()
    from sandbox import host_config

    if host_config.on_factory_host():
        return host_config.age_private_key()
    found = os.environ.get("AGE_PRIVATE_KEY") or os.environ.get("SOPS_AGE_KEY")
    return found.strip() if found and found.strip() else None

def fetch_github_file(owner: str, repo: str, path: str, token: str) -> str | None:
    """Read vault text; only a missing file returns None, failures propagate."""
    file = CentralConfigStore(owner, token, repo).read(path)
    return file.content.decode("utf-8") if file is not None else None

def _on_factory_host() -> bool:
    from sandbox import host_config

    return host_config.on_factory_host()

def decrypt_sops_payload(ciphertext: str, age_private_key: str | None = None, target_filename: str | None = None) -> str:
    """Decrypts a SOPS-encrypted payload string returning plaintext."""
    if not shutil.which("sops"):
        raise RuntimeError("sops executable not found in PATH.")

    env = os.environ.copy()
    if age_private_key:
        env["SOPS_AGE_KEY"] = age_private_key.strip()
    elif _on_factory_host():
        # The saved key was already looked up by the caller; an inherited environment key is stale.
        env.pop("SOPS_AGE_KEY", None)
        if DEFAULT_KEY_FILE.is_file():
            env["SOPS_AGE_KEY_FILE"] = str(DEFAULT_KEY_FILE)
    elif "SOPS_AGE_KEY" not in env and DEFAULT_KEY_FILE.is_file():
        env["SOPS_AGE_KEY_FILE"] = str(DEFAULT_KEY_FILE)

    suffix = Path(target_filename).suffix if target_filename else ".env"
    with tempfile.NamedTemporaryFile("w+", suffix=suffix or ".env", delete=False) as tmp:
        tmp.write(ciphertext)
        tmp_path = Path(tmp.name)

    try:
        cmd = ["sops", "decrypt"]
        if target_filename:
            cmd.extend(["--filename-override", target_filename])
        cmd.append(str(tmp_path))
        res = subprocess.run(cmd, capture_output=True, text=True, env=env, check=False)
        if res.returncode != 0:
            raise RuntimeError(f"SOPS decryption failed: {res.stderr.strip()}")
        return res.stdout
    finally:
        if tmp_path.is_file():
            tmp_path.unlink()

def fetch_vault_env_raw(
    repo_name: str,
    org_name: str | None = None,
    gh_token: str | None = None,
    age_key: str | None = None,
    env_repo_name: str = DEFAULT_VAULT_REPO,
    target_filename: str = "default.env",
) -> str | None:
    """Fetches and decrypts environment file text for a target repository from Central Config Store.

    Staging Credentials (``staging.env``) are refused here; ``sandbox.staging_env`` is their only reader (ADR 0136).
    """
    if is_staging_env_name(target_filename):
        raise ValueError("staging.env holds Staging Credentials and is not delivered; pull it explicitly by name.")
    clean_repo = repo_name.strip().rstrip("/")
    bare_repo = clean_repo.split("/", 1)[1] if "/" in clean_repo else clean_repo
    resolved_org = resolve_gh_org(org_name)
    resolved_token = resolve_gh_token(gh_token)
    resolved_age_key = resolve_age_key(age_key)

    if not resolved_org or not resolved_token:
        return None

    file_path = f"{ENV_STORE_PREFIX}/{bare_repo}/{target_filename}"
    ciphertext = fetch_github_file(resolved_org, env_repo_name, file_path, token=resolved_token)
    if not ciphertext:
        return None

    try:
        return decrypt_sops_payload(ciphertext, age_private_key=resolved_age_key, target_filename=target_filename)
    except TypeError:
        return decrypt_sops_payload(ciphertext, age_private_key=resolved_age_key)

def fetch_vault_env(
    repo_name: str,
    org_name: str | None = None,
    gh_token: str | None = None,
    age_key: str | None = None,
    env_repo_name: str = DEFAULT_VAULT_REPO,
    target_filename: str = "default.env",
) -> dict[str, str] | None:
    """Fetches and decrypts environment variables for a target repository from Central Config Store."""
    raw_text = fetch_vault_env_raw(repo_name=repo_name, org_name=org_name, gh_token=gh_token, age_key=age_key, env_repo_name=env_repo_name, target_filename=target_filename)
    return parse_env_text(raw_text) if raw_text is not None else None

def fetch_vault_env_bundle(
    repo_name: str,
    org_name: str | None = None,
    gh_token: str | None = None,
    age_key: str | None = None,
    env_repo_name: str = DEFAULT_VAULT_REPO,
) -> dict[str, Any] | None:
    """Fetches environment bundle (mapped files + manifest) for a repository from Central Config Store."""
    clean_repo = repo_name.strip().rstrip("/")
    bare_repo = clean_repo.split("/", 1)[1] if "/" in clean_repo else clean_repo
    resolved_org = resolve_gh_org(org_name)
    resolved_token = resolve_gh_token(gh_token)
    resolved_age_key = resolve_age_key(age_key)

    if not resolved_org or not resolved_token:
        return None

    env_map_path = f"{ENV_STORE_PREFIX}/{bare_repo}/env.map"
    raw_env_map = fetch_github_file(resolved_org, env_repo_name, env_map_path, token=resolved_token)
    mappings = [(s, d) for s, d in (parse_env_map(raw_env_map) if raw_env_map else []) if not is_staging_env_name(s)]
    raw_env_map = env_map_without_staging(raw_env_map) if raw_env_map else raw_env_map
    files: dict[str, str] = {}

    if mappings:
        for src, dest in mappings:
            try:
                decrypted = fetch_vault_env_raw(repo_name=bare_repo, org_name=resolved_org, gh_token=resolved_token, age_key=resolved_age_key, env_repo_name=env_repo_name, target_filename=src)
                if decrypted is not None:
                    files[src] = decrypted
                else:
                    warnings.warn(f"Mapped secret file '{src}' not found in {bare_repo} config env store.", UserWarning, stacklevel=2)
            except Exception as e:
                warnings.warn(f"Failed to decrypt mapped secret file '{src}' for {bare_repo}: {e}", UserWarning, stacklevel=2)
        return {"env_map_content": raw_env_map, "mappings": mappings, "files": files}

    default_env_text = fetch_vault_env_raw(repo_name=bare_repo, org_name=resolved_org, gh_token=resolved_token, age_key=resolved_age_key, env_repo_name=env_repo_name, target_filename="default.env")
    if default_env_text is not None:
        return {"env_map_content": "default.env=.env\n", "mappings": [("default.env", ".env")], "files": {"default.env": default_env_text}}
    return None

def fetch_vault_git_identity(
    repo_name: str,
    org_name: str | None = None,
    gh_token: str | None = None,
    age_key: str | None = None,
    env_repo_name: str = DEFAULT_VAULT_REPO,
) -> dict[str, str] | None:
    """Fetches and decrypts repository-specific git authorship from env/<repo>/git.env in Central Config Store."""
    return fetch_vault_env(repo_name=repo_name, org_name=org_name, gh_token=gh_token, age_key=age_key, env_repo_name=env_repo_name, target_filename="git.env")


@dataclass
class VaultBundle:
    """Encapsulated domain bundle containing decrypted secrets, base64 payload, and Git identity."""
    env_dict: dict[str, str] = field(default_factory=dict)
    encoded_bundle: str | None = None
    dotenv_b64: str | None = None
    git_author_name: str | None = None
    git_author_email: str | None = None
    tz: str | None = None
    files: dict[str, str] = field(default_factory=dict)


def resolve_sandbox_bundle(
    repo_name: str,
    org_name: str | None = None,
    gh_token: str | None = None,
    age_key: str | None = None,
    env_repo_name: str = DEFAULT_VAULT_REPO,
) -> VaultBundle | None:
    """Resolves and packages sandbox secrets, base64 payloads, and Git identity into a single domain bundle."""
    bundle = fetch_vault_env_bundle(
        repo_name=repo_name,
        org_name=org_name,
        gh_token=gh_token,
        age_key=age_key,
        env_repo_name=env_repo_name,
    )
    all_vars: dict[str, str] = {}
    raw_vault_env = None
    encoded_bundle = None

    if bundle and bundle.get("files"):
        encoded_bundle = base64.b64encode(json.dumps(bundle).encode("utf-8")).decode("ascii")
        for content in bundle["files"].values():
            if isinstance(content, str):
                all_vars.update(parse_env_text(content))
        raw_vault_env = bundle["files"].get("default.env") or next(iter(bundle["files"].values()), None)
    else:
        raw_vault_env = fetch_vault_env_raw(
            repo_name=repo_name,
            org_name=org_name,
            gh_token=gh_token,
            age_key=age_key,
            env_repo_name=env_repo_name,
        )
        if raw_vault_env is not None:
            all_vars = parse_env_text(raw_vault_env)
        else:
            fetched = fetch_vault_env(
                repo_name=repo_name,
                org_name=org_name,
                gh_token=gh_token,
                age_key=age_key,
                env_repo_name=env_repo_name,
            )
            if fetched is not None:
                all_vars = fetched
                raw_vault_env = serialize_env_dict(fetched)

    if not all_vars and not raw_vault_env and not bundle:
        return None

    dotenv_b64 = base64.b64encode(raw_vault_env.encode("utf-8")).decode("ascii") if raw_vault_env else None
    git_ident = fetch_vault_git_identity(
        repo_name=repo_name,
        org_name=org_name,
        gh_token=gh_token,
        age_key=age_key,
        env_repo_name=env_repo_name,
    ) or {}

    return VaultBundle(
        env_dict=all_vars,
        encoded_bundle=encoded_bundle,
        dotenv_b64=dotenv_b64,
        git_author_name=git_ident.get("GIT_AUTHOR_NAME"),
        git_author_email=git_ident.get("GIT_AUTHOR_EMAIL"),
        tz=all_vars.get("TZ"),
        files=bundle.get("files", {}) if bundle else {},
    )


class EnvStoreVault:
    """Domain adapter encapsulating Central Config Store (env/) pull, push, and bundle operations."""

    def __init__(
        self,
        org_name: str | None = None,
        gh_token: str | None = None,
        age_key: str | None = None,
        vault_repo: str = DEFAULT_VAULT_REPO,
    ):
        self.org_name = resolve_gh_org(org_name)
        self.gh_token = resolve_gh_token(gh_token)
        self.age_key = resolve_age_key(age_key)
        self.vault_repo = vault_repo

    def resolve_sandbox_bundle(self, repo_name: str) -> VaultBundle | None:
        """Resolves target repository sandbox secrets as an encapsulated VaultBundle."""
        return resolve_sandbox_bundle(
            repo_name=repo_name,
            org_name=self.org_name,
            gh_token=self.gh_token,
            age_key=self.age_key,
            env_repo_name=self.vault_repo,
        )

    def pull(
        self,
        repo_name: str | None = None,
        dest_file: Path | None = None,
        optional: bool = False,
    ) -> bool:
        """Pulls target repository environment secrets to a local .env destination."""
        from scripts.pull_repo_env import pull_repo_env
        return pull_repo_env(
            repo_name=repo_name,
            org_name=self.org_name,
            dest_file=dest_file,
            gh_token=self.gh_token,
            age_key=self.age_key,
            vault_repo=self.vault_repo,
            optional=optional,
        )

    def push(
        self,
        repo_dir: Path,
        env_file: Path | None = None,
        repo_name: str | None = None,
        dest_name: str | None = None,
        allow_binary: bool = False,
        push_all: bool = False,
    ) -> PushResult:
        """Encrypts and pushes local environment secrets to Central Config Store."""
        return push_repo_env(
            repo_dir=repo_dir,
            env_file=env_file,
            repo_name=repo_name,
            org_name=self.org_name,
            gh_token=self.gh_token,
            dest_name=dest_name,
            vault_repo=self.vault_repo,
            allow_binary=allow_binary,
            push_all=push_all,
        )


def detect_repo_name(repo_dir: Path | str | None = None) -> tuple[str | None, str]:
    """Detects GitHub owner and repository name from git remote origin."""
    path = Path(repo_dir) if repo_dir else Path.cwd()
    try:
        res = subprocess.run(["git", "-C", str(path), "remote", "get-url", "origin"], capture_output=True, text=True, check=False)
        if res.returncode == 0 and res.stdout.strip():
            m = re.search(r"github\.com[:/]([^/]+)/([^/\.]+)(?:\.git)?$", res.stdout.strip())
            if m:
                return m.group(1), m.group(2)
    except Exception:
        pass
    return None, path.resolve().name


from sandbox.env_store_push import (
    PushFileOutcome,
    PushResult,
    commit_to_env_store,
    ensure_gitignore,
    push_repo_env,
    push_repo_git_identity,
    run_sops_encrypt,
    resolve_age_recipient,
)
